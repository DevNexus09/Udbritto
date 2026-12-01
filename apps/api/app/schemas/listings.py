import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.qty import check_qty
from app.schemas.orgs import OrgType
from app.services.safety_rules import Kind, Storage
from app.services.transport import Estimate

Unit = Literal["portion", "kg", "pcs", "pack"]
Allergen = Literal["nuts", "dairy", "gluten", "shellfish", "egg", "soy", "beef", "pork"]
ListingState = Literal["active", "expired", "fully_claimed", "withdrawn"]
PhotoContentType = Literal["image/jpeg", "image/webp"]

MAX_PHOTOS = 4


class ListingIn(BaseModel):
    kind: Kind
    title_bn: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    quantity: Decimal
    unit: Unit
    price_per_unit: int = Field(ge=0, le=100_000)  # whole taka; 0 = donation
    storage: Storage
    cooked_at: AwareDatetime | None = None
    expiry_date: date | None = None
    allergens: list[Allergen] = Field(default_factory=list, max_length=8)
    photos: list[str] = Field(default_factory=list, max_length=MAX_PHOTOS)
    pickup_from: AwareDatetime
    deadline: AwareDatetime
    hygiene_ok: Literal[True]  # the donor declaration checkbox; the form can't submit without it
    ai_parse_id: int | None = None  # set when published from an AI draft (create only)
    need_id: uuid.UUID | None = None  # "offer for this need": alerts that need's org (create only)
    event_id: uuid.UUID | None = None  # posts this org's announced event (create only)

    @model_validator(mode="after")
    def _qty(self) -> Self:
        check_qty(self.unit, self.quantity)
        return self


class WithdrawIn(BaseModel):
    force: bool = False  # also cancel orders the restaurant already accepted
    reason: str | None = Field(default=None, max_length=500)


class ListingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    kind: Kind
    title_bn: str
    description: str | None
    quantity: float
    qty_remaining: float
    unit: Unit
    price_per_unit: int
    storage: Storage
    cooked_at: datetime | None
    expiry_date: date | None
    allergens: list[Allergen]
    photos: list[str]
    photo_urls: list[str]
    pickup_from: datetime
    deadline: datetime
    state: ListingState
    feeds: int | None  # people fed by what's left; None when unit can't say
    created_at: datetime


class MineOut(ListingOut):
    open_requests: int  # orders waiting for the restaurant's answer; 0 unless active
    nearby_needs: int  # open needs nearby for this kind and unit; 0 unless active


class BrowseOut(ListingOut):
    org_name_bn: str
    org_type: OrgType
    zone: str | None
    org_trust_score: float | None
    org_ratings_count: int
    lat: float  # blurred ~300 m
    lng: float
    distance_km: float | None  # None when the viewer has no org location (demo mode)
    transport: list[Estimate]


class TransportRateIn(BaseModel):
    base: int = Field(ge=0, le=10_000)
    per_km: int = Field(ge=0, le=1_000)
    kmh: int = Field(ge=1, le=120)


MAX_PHOTO_BYTES = 2 * 1024 * 1024


class PhotoIn(BaseModel):
    content_type: PhotoContentType
    size: int = Field(gt=0, le=MAX_PHOTO_BYTES)  # signed into the PUT, re-checked on publish


class PhotoUploadOut(BaseModel):
    key: str
    url: str
    upload_url: str


class SafetyRuleOut(BaseModel):
    storage: Storage
    max_hours: int
    base: Literal["cooked_at", "expiry_date", "posted_at"]
    kinds: list[Kind]


class SafetyRuleIn(BaseModel):
    max_hours: int = Field(ge=0, le=24 * 30)
