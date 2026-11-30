import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrgType = Literal["restaurant", "ngo", "orphanage", "community_kitchen"]
OrgStatus = Literal["pending", "approved", "rejected", "suspended"]
DocKind = Literal["trade_licence", "bfsa_reg", "ngo_reg", "social_welfare_reg"]
DocContentType = Literal["application/pdf", "image/jpeg", "image/webp"]
MAX_DOC_BYTES = 5 * 1024 * 1024


class OrgIn(BaseModel):
    type: OrgType
    name_bn: str = Field(min_length=2, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    # Bangladesh bounding box: catches swapped lat/lng and pins dropped at (0, 0).
    lat: float = Field(ge=20.5, le=26.7)
    lng: float = Field(ge=88.0, le=92.7)
    address: str = Field(min_length=5, max_length=500)
    zone: str | None = Field(default=None, max_length=50)
    # Normalised in the router so a bad number answers `invalid_phone`, not a generic 422.
    contact_phone: str = Field(max_length=32)
    contact_phone_alt: str | None = Field(default=None, max_length=32)


class OrgOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: OrgType
    name_bn: str
    name_en: str | None
    lat: float
    lng: float
    address: str
    zone: str | None
    contact_phone: str | None
    contact_phone_alt: str | None
    verification_status: OrgStatus
    review_note: str | None
    trust_score: float | None
    ratings_count: int
    request_blocked_until: datetime | None
    created_at: datetime


class RatingCommentOut(BaseModel):
    """Anonymised: no rater shown."""

    model_config = ConfigDict(from_attributes=True)

    stars: int
    tags: list[str]
    comment: str | None
    created_at: datetime


class TrustOut(BaseModel):
    trust_score: float | None
    ratings_count: int
    completion_rate: float | None  # last 90 days
    no_shows_30d: int
    top_tags: list[str]
    comments: list[RatingCommentOut] | None  # admins and the rated org only


class DocIn(BaseModel):
    kind: DocKind
    content_type: DocContentType
    size: int = Field(gt=0, le=MAX_DOC_BYTES)  # signed into the PUT, re-checked on confirm


class DocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: DocKind
    content_type: str
    created_at: datetime


class DocUploadOut(BaseModel):
    doc: DocOut
    upload_url: str


class MeOut(BaseModel):
    org: OrgOut | None
    role: str | None
    docs: list[DocOut]
    is_admin: bool


class AdminDocOut(DocOut):
    url: str


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str
    username: str
    role: str | None
    phone: str | None


class AdminOrgOut(BaseModel):
    org: OrgOut
    docs: list[AdminDocOut]
    trust: TrustOut
    members: list[MemberOut]  # each view is audited (PLAN AD4): it shows personal phones


class ReviewIn(BaseModel):
    action: Literal["approve", "reject", "suspend"]
    note: str | None = Field(default=None, max_length=1000)
