import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

InvoiceStatus = Literal["open", "issued", "paid", "void"]


class InvoiceOut(BaseModel):
    """One restaurant's fees for one month. `open` until the monthly job issues it (id set)."""

    id: int | None
    org_id: uuid.UUID
    org_name_bn: str
    month: str  # YYYY-MM
    orders: int
    food_value: int  # taka
    fee_amount: int  # taka
    status: InvoiceStatus
    issued_at: datetime | None
    paid_at: datetime | None
    paid_ref: str | None
    voided_reason: str | None
    overdue: bool  # issued more than 15 days ago and still unpaid


class PaidIn(BaseModel):
    paid_ref: str = Field(min_length=1, max_length=100)  # bKash trx id, receipt number


class InvoiceReasonIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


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


class ImpactMonth(BaseModel):
    month: str  # YYYY-MM, Dhaka time, by received date
    orders: int
    meals: float
    kg: float
    co2e_kg: int


class ImpactMeOut(ImpactOut):
    by_month: list[ImpactMonth]  # last 12 months with deliveries, oldest first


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
    ratings: int  # given in the period (PLAN §12 #1)
    avg_stars: float | None
    blocked_orgs: int  # request-blocked right now for repeated no-shows
