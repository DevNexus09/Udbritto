import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.listings import PhotoContentType, Unit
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
]
Condition = Literal["ok", "concerns", "unsafe"]
DeliveryMode = Literal["self", "rider", "restaurant_delivery"]
Party = Literal["donor", "recipient"]
Side = Literal["donor", "recipient", "admin"]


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
    group_id: uuid.UUID | None
    side: Side  # the caller's role in this order
    status: OrderStatus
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
    created_at: datetime


class OrderDetailOut(OrderOut):
    # Exact address and phones: only once the donor has accepted (PLAN §1 address privacy).
    donor_contact: Contact | None
    recipient_contact: Contact | None
    receipt_photo_url: str | None


class MessageOut(BaseModel):
    id: int
    side: Party
    body: str
    created_at: datetime


class PhotoUploadOut(BaseModel):
    key: str
    upload_url: str
