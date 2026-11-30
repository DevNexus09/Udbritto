import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AdminUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str
    username: str
    email: str
    email_verified_at: datetime | None
    phone: str | None
    is_admin: bool
    org_id: uuid.UUID | None
    org_name_bn: str | None = None
    role: str | None
    suspended_at: datetime | None
    suspend_reason: str | None
    deleted_at: datetime | None
    created_at: datetime


class AdminReasonIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: uuid.UUID | None
    actor_username: str | None = None
    action: str
    entity_id: str
    detail: dict[str, Any]
    at: datetime
