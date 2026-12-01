import uuid
from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.listings import Allergen, Unit
from app.services.safety_rules import Kind, Storage

Weekdays = int  # bitmask, Mon=1 … Sun=64


class TemplateIn(BaseModel):
    listing_id: uuid.UUID  # copied from this listing of the caller's own org
    weekdays: Weekdays = Field(ge=1, le=127)
    remind_at: time  # Dhaka-local


class TemplatePatch(BaseModel):
    weekdays: Weekdays | None = Field(default=None, ge=1, le=127)
    remind_at: time | None = None
    active: bool | None = None


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    kind: Kind
    title_bn: str
    description: str | None
    unit: Unit
    price_per_unit: int
    storage: Storage
    allergens: list[Allergen]
    weekdays: Weekdays
    remind_at: time
    active: bool
    last_reminded_on: date | None
    created_at: datetime
