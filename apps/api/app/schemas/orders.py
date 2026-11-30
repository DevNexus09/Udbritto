import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.listings import MAX_PHOTO_BYTES, PhotoContentType, Unit
from app.services.safety_rules import Kind

OrderStatus = Literal[
    "requested",
    "accepted",
    "transport_agreed",
    "ready_for_pickup",
    "picked_up",
    "completed",
    "declined",
    "cancelled",
    "disputed",
    "resolved",
    "expired",
    "no_show",
]
Condition = Literal["ok", "concerns", "unsafe"]
DeliveryMode = Literal["self", "rider", "restaurant_delivery"]
Party = Literal["donor", "recipient"]
Side = Literal["donor", "recipient", "admin"]
Actor = Literal["donor", "recipient", "admin", "system"]


# Quantities here are checked against the listing's unit in the router (check_qty).
class OrderIn(BaseModel):
    listing_id: uuid.UUID
    qty: Decimal
    need_id: uuid.UUID | None = None  # the caller's open need this order is for


class GroupOrderIn(BaseModel):
    """A split pickup: up to two listings from different restaurants, claimed all-or-nothing."""

    items: list[OrderIn] = Field(min_length=1, max_length=2)


class AcceptIn(BaseModel):
    qty: Decimal  # may be less than requested


class ReasonIn(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class DeclineIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class TransportIn(BaseModel):
    mode: DeliveryMode
    cost: int = Field(ge=0, le=100_000)
    rider_name: str | None = Field(default=None, max_length=100)
    rider_phone: str | None = Field(default=None, max_length=20)


class TransportAcceptIn(BaseModel):
    version: int = Field(ge=1)  # the proposal the user saw; 409 proposal_changed if not current


class ReceiveIn(BaseModel):
    qty_received: Decimal
    condition: Condition
    photo: str | None = Field(default=None, max_length=200)


class ResolveIn(BaseModel):
    note: str = Field(min_length=2, max_length=1000)
    # What the seller may bill for. Default: the received quantity. 0 for food that was unsafe.
    billable_qty: Decimal | None = None


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


class PhotoUploadIn(BaseModel):
    content_type: PhotoContentType
    size: int = Field(gt=0, le=MAX_PHOTO_BYTES)  # signed into the PUT, checked on receive


class PickupIn(BaseModel):
    code: str | None = Field(default=None, max_length=8)  # handover code; required of the donor


# Recipient rates donor / donor rates recipient (PLAN T1).
DONOR_TAGS = {"as_described", "good_packaging", "on_time", "quality_issue"}
RECIPIENT_TAGS = {"on_time", "polite", "no_show"}


class RatingIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    tags: list[str] = Field(default_factory=list, max_length=4)
    comment: str | None = Field(default=None, max_length=300)


class NoShowIn(BaseModel):
    party: Party  # who failed the pickup


class Contact(BaseModel):
    name_bn: str
    address: str
    lat: float
    lng: float
    phones: list[str]


class OrderOut(BaseModel):
    id: uuid.UUID
    listing_id: uuid.UUID
    listing_title: str
    kind: Kind
    unit: Unit
    deadline: datetime
    donor_org_id: uuid.UUID
    donor_name_bn: str
    recipient_org_id: uuid.UUID
    recipient_name_bn: str
    recipient_trust_score: float | None
    recipient_ratings_count: int
    group_id: uuid.UUID | None
    side: Side  # the caller's role in this order
    status: OrderStatus
    no_show_by: Party | None
    auto_completed: bool  # picked up but never confirmed; the job completed it
    need_id: uuid.UUID | None
    qty_requested: float
    qty_accepted: float | None
    unit_price: int
    accepted_at: datetime | None
    transport_mode: DeliveryMode | None
    transport_cost: int | None
    rider_name: str | None
    rider_phone: str | None
    transport_proposed_by: uuid.UUID | None
    transport_version: int  # send back in TransportAcceptIn
    transport_agreed_at: datetime | None
    picked_up_at: datetime | None
    qty_received: float | None
    condition: Condition | None
    received_at: datetime | None
    cancel_reason: str | None
    cancelled_by: uuid.UUID | None
    resolution_note: str | None
    handover_code: str | None  # the recipient's side only
    created_at: datetime


class OrderEventOut(BaseModel, from_attributes=True):
    at: datetime
    actor_kind: Actor
    from_status: OrderStatus | None
    to_status: OrderStatus
    data: dict[str, Any]


class OrderDetailOut(OrderOut):
    # Exact address and phones: only while the order is live (PLAN R5 contact privacy).
    donor_contact: Contact | None
    recipient_contact: Contact | None
    receipt_photo_url: str | None
    events: list[OrderEventOut]  # oldest first
    my_rating: int | None  # stars the caller's org gave
    can_rate: bool


class MessageOut(BaseModel):
    id: int
    side: Party
    body: str
    created_at: datetime


class PhotoUploadOut(BaseModel):
    key: str
    upload_url: str
