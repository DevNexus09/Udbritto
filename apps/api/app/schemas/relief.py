import uuid
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class ReliefZoneIn(BaseModel):
    title_bn: str = Field(min_length=2, max_length=200)
    title_en: str = Field(min_length=2, max_length=200)
    message_bn: str = Field(min_length=2, max_length=500)
    message_en: str = Field(min_length=2, max_length=500)
    lat: float = Field(ge=20.5, le=26.7)  # Bangladesh, as for org locations
    lng: float = Field(ge=88.0, le=92.7)
    radius_km: float = Field(ge=1, le=200)
    ends_at: AwareDatetime


class ReliefZoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title_bn: str
    title_en: str
    message_bn: str
    message_en: str
    lat: float
    lng: float
    radius_km: float
    active: bool
    ends_at: datetime
    created_at: datetime
