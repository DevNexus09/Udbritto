"""Food-safety deadline caps. Hours live in the safety_rules table; what they count from is here."""

from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SafetyRule

DHAKA = ZoneInfo("Asia/Dhaka")
Storage = Literal["hot_held", "ambient_cooked", "chilled", "sealed", "whole_produce"]
Kind = Literal["cooked_meal", "ingredient"]

# Starting values from PLAN §1. Seeded by the migration; admins change max_hours later.
DEFAULT_HOURS: dict[str, int] = {
    "hot_held": 4,
    "ambient_cooked": 2,
    "chilled": 24,
    "sealed": 0,  # the printed expiry date is the cap
    "whole_produce": 72,
}
# The time each cap counts from: cooked_at, the end of the expiry day, or when it was posted.
BASE: dict[str, Literal["cooked_at", "expiry_date", "posted_at"]] = {
    "hot_held": "cooked_at",
    "ambient_cooked": "cooked_at",
    "chilled": "cooked_at",
    "sealed": "expiry_date",
    "whole_produce": "posted_at",
}
STORAGE_FOR_KIND: dict[str, set[str]] = {
    "cooked_meal": {"hot_held", "ambient_cooked", "chilled"},
    "ingredient": {"sealed", "whole_produce"},
}


class SafetyError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def load_hours(db: AsyncSession) -> dict[str, int]:
    rows = await db.scalars(select(SafetyRule))
    return {**DEFAULT_HOURS, **{r.storage: r.max_hours for r in rows}}


def deadline_cap(
    hours: dict[str, int],
    kind: str,
    storage: str,
    cooked_at: datetime | None,
    expiry_date: date | None,
    posted_at: datetime,
) -> datetime:
    """Latest allowed pickup deadline. Raises SafetyError when a required field is missing."""
    if storage not in STORAGE_FOR_KIND[kind]:
        raise SafetyError("storage_kind_mismatch")
    base = BASE[storage]
    if base == "cooked_at":
        if cooked_at is None:
            raise SafetyError("cooked_at_required")
        if cooked_at > posted_at + timedelta(minutes=5):  # small allowance for clock skew
            raise SafetyError("cooked_at_future")
        start = cooked_at
    elif base == "expiry_date":
        if expiry_date is None:
            raise SafetyError("expiry_date_required")
        start = datetime.combine(expiry_date, time(23, 59, 59), DHAKA)
    else:
        start = posted_at
    return start + timedelta(hours=hours[storage])
