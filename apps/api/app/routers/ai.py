import hashlib
from datetime import UTC, datetime, timedelta

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import AuditLog, Org, User
from app.routers.listings import restaurant_org
from app.services.listing_parser import ListingDraft, ParseError, apply_safety, parse_listing
from app.services.safety_rules import load_hours

router = APIRouter(prefix="/ai", tags=["ai"])


class ParseIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


class ParseOut(BaseModel):
    parse_id: int  # send back as ListingIn.ai_parse_id when publishing
    draft: ListingDraft
    cap: datetime | None
    clamped: bool  # the AI's deadline was past the safety cap and was pulled back


@router.post("/parse-listing")
async def parse(
    body: ParseIn,
    org: Org = Depends(restaurant_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> ParseOut:
    now = datetime.now(UTC)
    # Count and insert under a per-org lock, so parallel parses can't both see "29 used".
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"ai_parse:{org.id}"))))
    used = await db.scalar(
        select(func.count()).where(
            AuditLog.action == "ai.parse_listing",
            AuditLog.entity_id == str(org.id),
            AuditLog.at > now - timedelta(days=1),
        )
    )
    if (used or 0) >= get_settings().ai_parses_per_org_per_day:
        raise HTTPException(429, "ai_quota")
    # Count the attempt before calling: failed calls cost money too.
    log = AuditLog(actor_id=user.id, action="ai.parse_listing", entity_id=str(org.id), detail={})
    db.add(log)
    await db.commit()

    try:
        draft = await parse_listing(body.text, now)
    except (ParseError, anthropic.AnthropicError) as e:  # refusal, outage, no key, rate limit
        raise HTTPException(502, "ai_failed") from e
    draft, cap, clamped = apply_safety(draft, await load_hours(db), now)
    # Draft kept for the AI edit rate; the raw text only as a fingerprint (privacy).
    digest = hashlib.sha256(body.text.encode()).hexdigest()
    log.detail = {"chars": len(body.text), "sha256": digest, "draft": draft.model_dump(mode="json")}
    await db.commit()
    return ParseOut(parse_id=log.id, draft=draft, cap=cap, clamped=clamped)
