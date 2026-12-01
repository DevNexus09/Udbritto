import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.qty import check_qty
from app.schemas.listings import Unit
from app.schemas.orgs import OrgType
from app.services.safety_rules import Kind
from app.services.transport import Mode

NeedState = Literal["open", "fulfilled", "closed", "expired"]


class NeedIn(BaseModel):
    category: Kind
    what: str = Field(min_length=2, max_length=500)
    quantity: Decimal
    unit: Unit
    max_budget_total: int = Field(ge=0, le=10_000_000)  # whole taka; 0 = donations only
    window_start: AwareDatetime
    window_end: AwareDatetime
    transport_modes: list[Mode] = Field(min_length=1, max_length=4)
    repeat_daily: bool = False  # window (at most 24 h) moves forward a day once it passes

    @model_validator(mode="after")
    def _qty(self) -> Self:
        check_qty(self.unit, self.quantity)
        return self


class NeedPatch(BaseModel):
    """Edit an open need. Unit and category stay: orders already count in that unit."""

    what: str = Field(min_length=2, max_length=500)
    quantity: Decimal
    max_budget_total: int = Field(ge=0, le=10_000_000)
    window_start: AwareDatetime
    window_end: AwareDatetime
    transport_modes: list[Mode] = Field(min_length=1, max_length=4)
    repeat_daily: bool = False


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
    repeat_daily: bool
    state: NeedState
    qty_covered: float  # accepted quantity of this need's live orders
    created_at: datetime


class NearNeedOut(NeedOut):
    org_name_bn: str
    org_type: OrgType
    zone: str | None
    distance_km: float
