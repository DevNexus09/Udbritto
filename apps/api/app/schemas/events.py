import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.orgs import OrgType

Occasion = Literal["wedding", "iftar", "feast", "other"]
EventStatus = Literal["announced", "posted", "cancelled"]


class EventIn(BaseModel):
    occasion: Occasion
    title_bn: str = Field(min_length=2, max_length=200)
    expected_at: AwareDatetime  # roughly when the food will be ready: now+2 h … now+14 d
    approx_portions: int = Field(ge=1, le=5000)
    notes: str | None = Field(default=None, max_length=1000)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    occasion: Occasion
    title_bn: str
    expected_at: datetime
    approx_portions: int
    notes: str | None
    status: EventStatus
    listing_id: uuid.UUID | None
    created_at: datetime


class MyEventOut(EventOut):
    interested: int  # recipient orgs that asked to be told when it's posted


class UpcomingEventOut(EventOut):
    org_name_bn: str
    org_type: OrgType
    zone: str | None
    distance_km: float
    i_am_interested: bool
