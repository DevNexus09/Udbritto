import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.schemas.listings import Unit
from app.schemas.orgs import OrgType
from app.services.safety_rules import Kind
from app.services.transport import Mode

NeedState = Literal["open", "closed", "expired"]


class NeedIn(BaseModel):
    category: Kind
    what: str = Field(min_length=2, max_length=500)
    quantity: float = Field(gt=0, le=100_000)
    unit: Unit
    max_budget_total: int = Field(ge=0, le=10_000_000)  # whole taka; 0 = donations only
    window_start: AwareDatetime
    window_end: AwareDatetime
    transport_modes: list[Mode] = Field(min_length=1, max_length=4)


class NeedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    category: Kind
    what: str
    quantity: float
    unit: Unit
    max_budget_total: int
    window_start: datetime
    window_end: datetime
    transport_modes: list[Mode]
    state: NeedState
    created_at: datetime


class NearNeedOut(NeedOut):
    org_name_bn: str
    org_type: OrgType
    zone: str | None
    distance_km: float
