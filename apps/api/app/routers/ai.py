import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import current_user
from app.models import Org, User
from app.routers.listings import restaurant_org
from app.services.listing_parser import (
    ListingDraft,
    ParseError,
    apply_safety,
    parse_detail,
    parse_listing,
    take_parse_quota,
)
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
    log = await take_parse_quota(db, org.id, user.id)
    if log is None:
        raise HTTPException(429, "ai_quota")

    try:
        draft = await parse_listing(body.text, now)
    except ParseError as e:  # every route refused, down, rate limited, keyless or invalid
        logging.getLogger(__name__).warning("listing parse failed: %s", type(e).__name__)
        raise HTTPException(502, "ai_failed") from e
    draft, cap, clamped = apply_safety(draft, await load_hours(db), now)
    log.detail = parse_detail(body.text, draft)
    await db.commit()
    return ParseOut(parse_id=log.id, draft=draft, cap=cap, clamped=clamped)
