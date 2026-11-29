import uuid
from datetime import datetime

from pydantic import BaseModel


class InvoiceOut(BaseModel):
    """One restaurant's fees for one month."""

    org_id: uuid.UUID
    org_name_bn: str
    month: str  # YYYY-MM
    orders: int
    food_value: int  # taka
    fee_amount: int  # taka
    paid: bool  # every row in the month is paid
    paid_at: datetime | None


class ImpactOut(BaseModel):
    """Delivered food only (completed or resolved orders, by received quantity)."""

    orders: int
    meals: float  # portions
    kg: float
    items: float  # pcs + packs
    taka_paid: int  # what recipients paid for the food
    taka_saved: int  # estimate: market value minus what was paid
    co2e_kg: int  # estimate
    orgs: int  # platform: recipients served; per org: distinct partners


class NoShowOrg(BaseModel):
    org_id: uuid.UUID
    name_bn: str
    no_shows: int


class MetricsOut(BaseModel):
    """Weekly pilot review (PLAN Phase 10). Rates are 0-1, None when there's nothing to divide."""

    days: int
    listings_posted: int
    listings_claimed: int  # with at least one accepted order
    claim_rate: float | None
    median_minutes_to_claim: float | None  # posting -> first request
    orders_accepted: int
    no_shows: int  # accepted, never picked up, listing deadline passed
    no_show_rate: float | None
    disputes: int
    ai_drafts: int  # listings published from an AI draft
    ai_edited: int  # ... where the manager changed a key field before publishing
    ai_edit_rate: float | None
    repeat_no_shows: list[NoShowOrg]  # recipients with 2+ no-shows in the period
