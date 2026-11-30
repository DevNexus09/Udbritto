import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Stable constraint names so Alembic autogenerate produces clean diffs.
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    phone: Mapped[str] = mapped_column(String(16), unique=True)  # E.164, e.g. +8801712345678
    locale: Mapped[str] = mapped_column(String(2), default="bn")
    org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orgs.id"), index=True)
    role: Mapped[str | None] = mapped_column(String(8))  # manager | staff
    # Notification types this user doesn't want pushed (the bell still lists them).
    muted: Mapped[list[str]] = mapped_column(ARRAY(String(24)), default=list, server_default="{}")
    # Set by DELETE /auth/me: the row stays (orders point at it) but the phone is scrubbed.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


ORG_TYPES = ("restaurant", "ngo", "orphanage", "community_kitchen")
ORG_STATUSES = ("pending", "approved", "rejected", "suspended")


class Org(Base):
    __tablename__ = "orgs"
    __table_args__ = (
        CheckConstraint(f"type IN {ORG_TYPES}", name="type"),
        CheckConstraint(f"verification_status IN {ORG_STATUSES}", name="verification_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    type: Mapped[str] = mapped_column(String(20))
    name_bn: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str | None] = mapped_column(String(200))
    # shortcut: plain lat/lng + bounding box + haversine (app/services/transport.py), no PostGIS.
    # Add a geography(Point) column + GiST index if orgs grow past ~10k.
    lat: Mapped[float] = mapped_column(index=True)
    lng: Mapped[float]
    address: Mapped[str] = mapped_column(String(500))
    zone: Mapped[str | None] = mapped_column(String(50))
    verification_status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    review_note: Mapped[str | None] = mapped_column(String(1000))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VerificationDoc(Base):
    __tablename__ = "verification_docs"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    storage_key: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OtpCode(Base):
    __tablename__ = "otp_codes"
    __table_args__ = (
        Index("ix_otp_codes_phone_created", "phone", "created_at"),
        Index("ix_otp_codes_ip_created", "ip", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(16))
    code_hash: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(INET)
    attempts: Mapped[int] = mapped_column(default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # All tokens from one login share a family; reuse of a rotated token revokes the family.
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


STORAGES = ("hot_held", "ambient_cooked", "chilled", "sealed", "whole_produce")
LISTING_STATUSES = ("active", "fully_claimed", "withdrawn")  # "expired" is computed from deadline


class SafetyRule(Base):
    """Admin-editable max hours per storage type. What each rule counts from lives in code."""

    __tablename__ = "safety_rules"

    storage: Mapped[str] = mapped_column(String(16), primary_key=True)
    max_hours: Mapped[int]


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (
        CheckConstraint("kind IN ('cooked_meal', 'ingredient')", name="kind"),
        CheckConstraint(f"storage IN {STORAGES}", name="storage"),
        CheckConstraint(f"status IN {LISTING_STATUSES}", name="status"),
        CheckConstraint("qty_remaining >= 0", name="qty_remaining"),
        CheckConstraint("price_per_unit >= 0", name="price_per_unit"),
        Index(
            "ix_listings_active_deadline",
            "deadline",
            postgresql_where="status = 'active'",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    title_bn: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(2000))
    quantity: Mapped[float]
    qty_remaining: Mapped[float]
    unit: Mapped[str] = mapped_column(String(8))  # portion | kg | pcs | pack
    price_per_unit: Mapped[int] = mapped_column(default=0)  # whole taka; 0 = donation
    storage: Mapped[str] = mapped_column(String(16))
    cooked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expiry_date: Mapped[date | None]
    allergens: Mapped[list[str]] = mapped_column(ARRAY(String(12)), default=list)
    photos: Mapped[list[str]] = mapped_column(ARRAY(String(200)), default=list)  # R2 keys
    pickup_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(14), default="active")
    # The ai.parse_listing audit row this was published from; its draft gives the AI edit rate.
    ai_parse_id: Mapped[int | None] = mapped_column(ForeignKey("audit_log.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


TRANSPORT_MODES = ("rickshaw", "cng", "bike", "van")


class TransportRate(Base):
    """Admin-editable fare table. Defaults live in app/services/transport.py."""

    __tablename__ = "transport_rates"

    mode: Mapped[str] = mapped_column(String(10), primary_key=True)
    base: Mapped[int]  # taka
    per_km: Mapped[int]  # taka
    kmh: Mapped[int]  # average city speed, for travel-time estimates


NEED_STATUSES = ("open", "closed")


class Need(Base):
    __tablename__ = "needs"
    __table_args__ = (
        CheckConstraint("category IN ('cooked_meal', 'ingredient')", name="category"),
        CheckConstraint(f"status IN {NEED_STATUSES}", name="status"),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("max_budget_total >= 0", name="max_budget_total"),
        CheckConstraint("window_start < window_end", name="window"),
        Index("ix_needs_open_window_end", "window_end", postgresql_where="status = 'open'"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    category: Mapped[str] = mapped_column(String(12))
    what: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[float]
    unit: Mapped[str] = mapped_column(String(8))
    max_budget_total: Mapped[int] = mapped_column(default=0)  # whole taka; 0 = donations only
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    transport_modes: Mapped[list[str]] = mapped_column(ARRAY(String(10)), default=list)
    status: Mapped[str] = mapped_column(String(8), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


ORDER_STATUSES = (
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
)
CONDITIONS = ("ok", "concerns", "unsafe")
DELIVERY_MODES = ("self", "rider", "restaurant_delivery")


class Order(Base):
    """One recipient's request for one listing. Split pickups share a group_id."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(f"status IN {ORDER_STATUSES}", name="status"),
        CheckConstraint(f"condition IN {CONDITIONS}", name="condition"),
        CheckConstraint(f"transport_mode IN {DELIVERY_MODES}", name="transport_mode"),
        CheckConstraint("qty_requested > 0", name="qty_requested"),
        CheckConstraint("qty_accepted > 0 AND qty_accepted <= qty_requested", name="qty_accepted"),
        CheckConstraint("qty_received >= 0", name="qty_received"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    listing_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("listings.id"), index=True)
    recipient_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    qty_requested: Mapped[float]
    qty_accepted: Mapped[float | None]
    unit_price: Mapped[int]  # price_per_unit when requested, so later edits don't change it
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Transport agreement: one side proposes, the other accepts; a counter-proposal overwrites.
    transport_mode: Mapped[str | None] = mapped_column(String(20))
    transport_cost: Mapped[int | None]  # taka, paid between the two orgs, never through us
    rider_name: Mapped[str | None] = mapped_column(String(100))
    rider_phone: Mapped[str | None] = mapped_column(String(16))
    # +1 on every proposal; accept must name the version it saw (no accepting a swapped offer).
    transport_version: Mapped[int] = mapped_column(default=0, server_default="0")
    transport_proposed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orgs.id"))
    transport_proposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transport_agreed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    qty_received: Mapped[float | None]
    condition: Mapped[str | None] = mapped_column(String(10))
    receipt_photo: Mapped[str | None] = mapped_column(String(200))  # private-bucket key
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orgs.id"))
    resolution_note: Mapped[str | None] = mapped_column(String(1000))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # deadline push
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FeeEntry(Base):
    """One completed sale, billed monthly to the selling restaurant (PLAN §1.6, Phase 8)."""

    __tablename__ = "fee_ledger"
    __table_args__ = (Index("ix_fee_ledger_org_month", "org_id", "invoice_month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"))  # the seller, who's invoiced
    food_value: Mapped[int]  # whole taka: billable qty x unit price, transport excluded
    fee_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))  # snapshot of the rate at the time
    fee_amount: Mapped[int]  # whole taka
    invoice_month: Mapped[str] = mapped_column(String(7))  # YYYY-MM in Dhaka time
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrderMessage(Base):
    __tablename__ = "order_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PushSubscription(Base):
    """One browser/device. An endpoint belongs to whoever subscribed it last on that device."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    """In-app bell entry. Text is rendered from type + payload when read (app/services/notify)."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistantMessage(Base):
    """Chat history for the Bangla assistant: one rolling thread per user, kept for review.

    shortcut: no separate threads table. The deadline-reminders job deletes rows past 30 days.
    """

    __tablename__ = "assistant_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        Index("ix_assistant_messages_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(String(8000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKey(Base):
    """Stored response for a retried POST with the same Idempotency-Key (app/idempotency.py).
    Purged after 24 h by the jobs cleanup."""

    __tablename__ = "idempotency_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    status_code: Mapped[int]
    body: Mapped[Any] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class JobRun(Base):
    """One run of a scheduled job (POST /internal/jobs/<name>)."""

    __tablename__ = "job_runs"
    __table_args__ = (Index("ix_job_runs_name_started", "name", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool | None]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
