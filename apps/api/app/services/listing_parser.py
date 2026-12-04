"""Bangla/Banglish surplus message -> draft listing. A manager reviews it before publishing."""

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuditLog
from app.qty import UNIT_STEP, to_step
from app.schemas.listings import Allergen, Unit
from app.services.llm import LLMError, complete
from app.services.safety_rules import DHAKA, Kind, SafetyError, Storage, deadline_cap


class ListingDraft(BaseModel):
    kind: Kind
    title_bn: str = Field(description="Short food name in Bangla, e.g. চিকেন বিরিয়ানি")
    quantity: float | None
    unit: Unit
    price_per_unit: int | None = Field(description="Whole taka per unit. 0 for a donation.")
    storage: Storage
    cooked_at: datetime | None = Field(description="ISO 8601 with +06:00 offset")
    expiry_date: date | None
    deadline: datetime | None = Field(description="Latest pickup time, ISO 8601 with +06:00")
    allergens: list[Allergen]
    notes: str | None = Field(description="Anything useful not captured above, in Bangla")
    uncertain_fields: list[str] = Field(
        description="Names of fields above that were guessed or not stated in the message"
    )


# Stable, so providers can cache it; the current time goes in the user message instead.
SYSTEM = """You turn a Bangladeshi restaurant manager's message about surplus food into a draft \
listing for Udbritto, a food-rescue app. Messages are in Bangla, Banglish (Bangla in Latin \
letters) or English, often mixed, with Bangla or Latin digits.

Rules:
- kind: "cooked_meal" for prepared food (biryani, khichuri, curry, bread, sweets); "ingredient" \
for raw vegetables, rice, lentils, spices, packaged or sealed goods.
- unit: plate/প্লেট/বাটি/প্যাকেট খাবার -> "portion"; কেজি/kg -> "kg"; টা/পিস/pcs -> "pcs"; \
sealed packs/প্যাকেট (ingredients) -> "pack".
- price_per_unit: whole taka per one unit. Free/ফ্রি/দান/donation -> 0. If only a total price is \
given, divide by quantity and round. null and listed as uncertain if not stated.
- storage for cooked meals: "hot_held" if kept hot/গরম, "chilled" if in a fridge/ফ্রিজ, otherwise \
"ambient_cooked". For ingredients: "sealed" if packaged with a printed expiry, else \
"whole_produce".
- Times: resolve relative times (আজ রাতে ১০টা = today 22:00, কাল সকাল = tomorrow morning) against \
the current Asia/Dhaka time given in the message. Always output +06:00 offsets. "রাত ১০টার মধ্যে" \
is the deadline. A clock time with no day means its next occurrence after now (at 20:00, "৩টার \
মধ্যে" is tomorrow 15:00). Midnight (রাত ১২টা, 12 at night) is 00:00 of the next day, never \
of today. If cooking time is not stated for a cooked meal, leave cooked_at null and list it \
as uncertain.
- allergens: only those clearly implied (beef in গরুর মাংস/kala bhuna, dairy in পায়েস/দই, egg in \
ডিম, nuts in বাদাম, shellfish in চিংড়ি). Never guess pork.
- title_bn: always in Bangla script.
- uncertain_fields: every field you guessed or that the message did not state, using the exact \
field names. Prefer marking uncertain over silently guessing."""


# Free-tier thinking models (nemotron) take 15-30 s under load; Gemini 503s come back in ~1 s.
ROUTE_TIMEOUT = 40.0
PARSE_DEADLINE = 60.0  # whole parse, across routes; then the manager fills the form by hand

# The schema rides in the prompt too: json_object mode works on every route, json_schema doesn't.
INSTRUCTIONS = (
    f"{SYSTEM}\n\nReply with one JSON object only, no prose, matching this JSON Schema:\n"
    f"{json.dumps(ListingDraft.model_json_schema(), ensure_ascii=False)}"
)


def _read(choice: dict[str, Any]) -> ListingDraft:
    """A route's reply as a draft; ValueError (incl. ValidationError) sends it to the next."""
    if choice.get("finish_reason") == "content_filter":
        raise ValueError("refused")
    text = (choice["message"].get("content") or "").strip()
    text = text.removeprefix("```json").removeprefix("```").removesuffix("```")  # some add fences
    return ListingDraft.model_validate_json(text)


async def parse_listing(text: str, now: datetime) -> ListingDraft:
    """One call down the LLM route chain. Raises ParseError when no route gives a valid draft."""
    local = now.astimezone(DHAKA)
    body = {
        "messages": [
            {"role": "system", "content": INSTRUCTIONS},
            {
                "role": "user",
                "content": f"Current time in Dhaka: {local:%Y-%m-%d %H:%M (%A)}\n\n"
                f"Message:\n{text}",
            },
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
        # Thinking models (nemotron) spend ~1.5k tokens reasoning; 2000 left some replies empty.
        "max_tokens": 4000,
        "reasoning_effort": "low",
    }
    try:
        async with asyncio.timeout(PARSE_DEADLINE):
            draft = await complete(body, get_settings().listing_parse_routes, _read, ROUTE_TIMEOUT)
    except (LLMError, TimeoutError) as e:
        raise ParseError("ai_failed") from e
    for field in ("cooked_at", "deadline"):  # the schema can't force an offset; assume Dhaka
        value = getattr(draft, field)
        if value is not None and value.tzinfo is None:
            setattr(draft, field, value.replace(tzinfo=DHAKA))
    return draft


class ParseError(Exception):
    pass


def apply_safety(
    draft: ListingDraft, hours: dict[str, int], now: datetime
) -> tuple[ListingDraft, datetime | None, bool]:
    """Clamp the deadline to the safety cap and round the quantity to the unit's step.
    Returns (draft, cap, clamped)."""
    uncertain = set(draft.uncertain_fields)
    if draft.quantity is not None:
        q = max(UNIT_STEP[draft.unit], to_step(draft.unit, Decimal(str(draft.quantity))))
        if q != Decimal(str(draft.quantity)):
            uncertain.add("quantity")
        draft.quantity = float(q)
    try:
        cap: datetime | None = deadline_cap(
            hours, draft.kind, draft.storage, draft.cooked_at, draft.expiry_date, now
        )
    except SafetyError as e:
        cap = None
        uncertain.add(
            e.code.removesuffix("_required")
            .removesuffix("_future")
            .replace("storage_kind_mismatch", "storage")
        )
    clamped = False
    if cap is not None and (draft.deadline is None or draft.deadline > cap):
        clamped = draft.deadline is not None
        draft.deadline = cap
        uncertain.add("deadline")
    if draft.deadline is None:
        uncertain.add("deadline")
    draft.uncertain_fields = sorted(uncertain)
    return draft, cap, clamped


async def take_parse_quota(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID
) -> AuditLog | None:
    """Count one AI parse against the org's daily quota, shared by the parse endpoint and the
    assistant's draft tool (PLAN L7, AI2). None = used up. Commits before the paid call, so
    failed calls count too; the caller fills `detail` afterwards."""
    now = datetime.now(UTC)
    # Count and insert under a per-org lock, so parallel parses can't both see "29 used".
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"ai_parse:{org_id}"))))
    used = await db.scalar(
        select(func.count()).where(
            AuditLog.action == "ai.parse_listing",
            AuditLog.entity_id == str(org_id),
            AuditLog.at > now - timedelta(days=1),
        )
    )
    if (used or 0) >= get_settings().ai_parses_per_org_per_day:
        await db.commit()  # releases the lock; not rollback, which would expire loaded rows
        return None
    log = AuditLog(actor_id=user_id, action="ai.parse_listing", entity_id=str(org_id), detail={})
    db.add(log)
    await db.commit()
    return log


def parse_detail(text: str, draft: ListingDraft) -> dict[str, object]:
    """Draft kept for the AI edit rate; the raw text only as a fingerprint (privacy)."""
    digest = hashlib.sha256(text.encode()).hexdigest()
    return {"chars": len(text), "sha256": digest, "draft": draft.model_dump(mode="json")}
