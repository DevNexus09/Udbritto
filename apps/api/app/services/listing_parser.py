"""Bangla/Banglish surplus message -> draft listing. A manager reviews it before publishing."""

import logging
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

from anthropic import AsyncAnthropic
from pydantic import BaseModel, Field

from app.config import get_settings
from app.qty import UNIT_STEP, to_step
from app.schemas.listings import Allergen, Unit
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


# Stable, so it stays cacheable; the current time goes in the user message instead.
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
is the deadline. If cooking time is not stated for a cooked meal, leave cooked_at null and list it \
as uncertain.
- allergens: only those clearly implied (beef in গরুর মাংস/kala bhuna, dairy in পায়েস/দই, egg in \
ডিম, nuts in বাদাম, shellfish in চিংড়ি). Never guess pork.
- title_bn: always in Bangla script.
- uncertain_fields: every field you guessed or that the message did not state, using the exact \
field names. Prefer marking uncertain over silently guessing."""


@lru_cache
def _client() -> AsyncAnthropic:
    return AsyncAnthropic(
        api_key=get_settings().anthropic_api_key or None, timeout=20.0, max_retries=1
    )


async def parse_listing(text: str, now: datetime) -> ListingDraft:
    """One Claude call. Raises ParseError when the model refuses or returns nothing usable."""
    local = now.astimezone(DHAKA)
    try:
        response = await _client().beta.messages.parse(
            model=get_settings().ai_model,
            max_tokens=4000,
            system=SYSTEM,
            cache_control={"type": "ephemeral"},
            output_config={"effort": "low"},  # short extraction; thinking can't be turned off
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[
                {
                    "role": "user",
                    "content": f"Current time in Dhaka: {local:%Y-%m-%d %H:%M (%A)}\n\n"
                    f"Message:\n{text}",
                }
            ],
            output_format=ListingDraft,
        )
    except TypeError as e:  # the SDK raises this when no API key or profile is configured
        logging.getLogger(__name__).exception("Claude client not configured")
        raise ParseError("ai_failed") from e
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise ParseError("ai_failed")
    draft: ListingDraft = response.parsed_output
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
