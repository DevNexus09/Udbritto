import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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
    __table_args__ = (
        Index("uq_users_phone", "phone", unique=True, postgresql_where=text("phone IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    first_name: Mapped[str] = mapped_column(String(60))
    last_name: Mapped[str] = mapped_column(String(60))
    username: Mapped[str] = mapped_column(String(30), unique=True)  # ^[a-z0-9_.]{3,30}$, lowercase
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lowercase
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_hash: Mapped[str] = mapped_column(Text)  # argon2id
    # Optional personal phone, verified in the profile. E.164, e.g. +8801712345678
    phone: Mapped[str | None] = mapped_column(String(14))
    phone_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_admin: Mapped[bool] = mapped_column(default=False, server_default=false())
    failed_logins: Mapped[int] = mapped_column(default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Access tokens issued before this are rejected.
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    locale: Mapped[str] = mapped_column(String(2), default="bn")
    org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orgs.id"), index=True)
    role: Mapped[str | None] = mapped_column(String(8))  # manager | staff
    # Notification types this user doesn't want pushed (the bell still lists them).
    muted: Mapped[list[str]] = mapped_column(ARRAY(String(24)), default=list, server_default="{}")
    # Email critical events when the user has no working push subscription (PLAN N5).
    email_fallback: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Admin suspension (PLAN AD1): login and every token are refused while set.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspend_reason: Mapped[str | None] = mapped_column(String(500))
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
    lng: Mapped[float] = mapped_column(index=True)
    address: Mapped[str] = mapped_column(String(500))
    zone: Mapped[str | None] = mapped_column(String(50))
    # What counterparties call (E.164). Required on create; nullable only for orgs made before
    # it existed, and approval refuses an org without one.
    contact_phone: Mapped[str | None] = mapped_column(String(14))
    contact_phone_alt: Mapped[str | None] = mapped_column(String(14))
    verification_status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    review_note: Mapped[str | None] = mapped_column(String(1000))
    # Trust (PLAN T1/T3): recomputed by app/services/trust.py on each rating and nightly.
    trust_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    ratings_count: Mapped[int] = mapped_column(default=0, server_default="0")
    no_show_count_30d: Mapped[int] = mapped_column(default=0, server_default="0")
    request_blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VerificationDoc(Base):
    __tablename__ = "verification_docs"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    storage_key: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(64))
    # False until POST /orgs/me/docs/{id}/confirm has checked the object in R2.
    uploaded: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_action_entity_at", "action", "entity_id", "at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


AUTH_TOKEN_PURPOSES = ("email_verify", "password_reset", "phone_otp")


class AuthToken(Base):
    """One-time secrets sent to the user: email links and phone OTP codes (HMAC'd, never raw)."""

    __tablename__ = "auth_tokens"
    __table_args__ = (
        CheckConstraint(f"purpose IN {AUTH_TOKEN_PURPOSES}", name="purpose"),
        Index("ix_auth_tokens_user_purpose_created", "user_id", "purpose", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(16))
    # phone_otp only: the number being verified; becomes users.phone once the code matches.
    phone: Mapped[str | None] = mapped_column(String(14), index=True)
    # Not unique: the same user can draw the same 6-digit OTP twice.
    token_hash: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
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
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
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
        Index("ix_listings_active_kind_unit", "kind", "unit", postgresql_where="status = 'active'"),
        Index("ix_listings_org_created", "org_id", "created_at"),
        # One listing per AI parse, so the edit rate counts each draft once.
        Index(
            "uq_listings_ai_parse_id",
            "ai_parse_id",
            unique=True,
            postgresql_where="ai_parse_id IS NOT NULL",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    title_bn: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(2000))
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 1))  # unit steps: app/qty.py
    qty_remaining: Mapped[Decimal] = mapped_column(Numeric(10, 1))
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


class ListingTemplate(Base):
    """A regular offer: copied from one of the org's listings, it reminds the restaurant to post
    it again on the chosen weekdays. It never posts by itself."""

    __tablename__ = "listing_templates"
    __table_args__ = (
        CheckConstraint("kind IN ('cooked_meal', 'ingredient')", name="kind"),
        CheckConstraint(f"storage IN {STORAGES}", name="storage"),
        CheckConstraint("price_per_unit >= 0", name="price_per_unit"),
        CheckConstraint("weekdays BETWEEN 1 AND 127", name="weekdays"),
        Index("ix_listing_templates_due", "remind_at", postgresql_where="active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    title_bn: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(2000))
    unit: Mapped[str] = mapped_column(String(8))
    price_per_unit: Mapped[int] = mapped_column(default=0)  # whole taka; 0 = donation
    storage: Mapped[str] = mapped_column(String(16))
    allergens: Mapped[list[str]] = mapped_column(ARRAY(String(12)), default=list)
    weekdays: Mapped[int] = mapped_column(SmallInteger)  # bitmask, Mon=1 … Sun=64
    remind_at: Mapped[time] = mapped_column(Time)  # Dhaka-local
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    last_reminded_on: Mapped[date | None]  # Dhaka-local date, so it fires once a day
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReliefZone(Base):
    """A disaster area drawn by an admin: inside it, browse and need alerts reach twice as far
    and dry goods sort first (app/services/relief.py)."""

    __tablename__ = "relief_zones"
    __table_args__ = (CheckConstraint("radius_km BETWEEN 1 AND 200", name="radius_km"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    title_bn: Mapped[str] = mapped_column(String(200))
    title_en: Mapped[str] = mapped_column(String(200))
    message_bn: Mapped[str] = mapped_column(String(500))
    message_en: Mapped[str] = mapped_column(String(500))
    lat: Mapped[float]
    lng: Mapped[float]
    radius_km: Mapped[float]  # straight-line km
    active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


EVENT_OCCASIONS = ("wedding", "iftar", "feast", "other")
EVENT_STATUSES = ("announced", "posted", "cancelled")


class EventAnnouncement(Base):
    """A restaurant tells nearby recipients about a large offer ahead of time. Posting it links
    exactly one listing (the normal listing flow and safety rules); it can't be posted twice."""

    __tablename__ = "event_announcements"
    __table_args__ = (
        CheckConstraint(f"occasion IN {EVENT_OCCASIONS}", name="occasion"),
        CheckConstraint(f"status IN {EVENT_STATUSES}", name="status"),
        CheckConstraint("approx_portions BETWEEN 1 AND 5000", name="approx_portions"),
        Index(
            "ix_event_announcements_upcoming",
            "expected_at",
            postgresql_where="status = 'announced'",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    occasion: Mapped[str] = mapped_column(String(10))
    title_bn: Mapped[str] = mapped_column(String(200))
    expected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    approx_portions: Mapped[int]
    notes: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(10), default="announced")
    listing_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("listings.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventInterest(Base):
    __tablename__ = "event_interest"

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("event_announcements.id", ondelete="CASCADE"), primary_key=True
    )
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


TRANSPORT_MODES = ("rickshaw", "cng", "bike", "van")


class TransportRate(Base):
    """Admin-editable fare table. Defaults live in app/services/transport.py."""

    __tablename__ = "transport_rates"

    mode: Mapped[str] = mapped_column(String(10), primary_key=True)
    base: Mapped[int]  # taka
    per_km: Mapped[int]  # taka
    kmh: Mapped[int]  # average city speed, for travel-time estimates


NEED_STATUSES = ("open", "fulfilled", "closed")


class Need(Base):
    __tablename__ = "needs"
    __table_args__ = (
        CheckConstraint("category IN ('cooked_meal', 'ingredient')", name="category"),
        CheckConstraint(f"status IN {NEED_STATUSES}", name="status"),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("max_budget_total >= 0", name="max_budget_total"),
        CheckConstraint("window_start < window_end", name="window"),
        Index("ix_needs_open_window_end", "window_end", postgresql_where="status = 'open'"),
        Index("ix_needs_org_created", "org_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    category: Mapped[str] = mapped_column(String(12))
    what: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 1))
    unit: Mapped[str] = mapped_column(String(8))
    max_budget_total: Mapped[int] = mapped_column(default=0)  # whole taka; 0 = donations only
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    transport_modes: Mapped[list[str]] = mapped_column(ARRAY(String(10)), default=list)
    status: Mapped[str] = mapped_column(String(10), default="open")
    # Daily: once the window passes, it moves to the same hours the next day (services/needs.py).
    repeat_daily: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Last need_match alert; new-listing alerts are throttled to one per 30 min per need.
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
    "expired",  # never accepted before the listing deadline (order-lifecycle job)
    "no_show",  # accepted but not picked up by deadline + 60 min (order-lifecycle job)
)
ORDER_ACTORS = ("donor", "recipient", "admin", "system")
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
        CheckConstraint("no_show_by IN ('donor', 'recipient')", name="no_show_by"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    listing_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("listings.id"), index=True)
    recipient_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    need_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("needs.id"), index=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    no_show_by: Mapped[str | None] = mapped_column(String(10))  # who failed the pickup
    # Picked up but never confirmed within 24 h: completed by the job with qty_received = accepted.
    auto_completed: Mapped[bool] = mapped_column(server_default=false())
    qty_requested: Mapped[Decimal] = mapped_column(Numeric(10, 1))
    qty_accepted: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    # Snapshots taken when requested, so later listing edits don't rewrite the order or invoice.
    unit_price: Mapped[int]
    title_snapshot: Mapped[str] = mapped_column(String(200))
    unit_snapshot: Mapped[str] = mapped_column(String(8))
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
    qty_received: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    condition: Mapped[str | None] = mapped_column(String(10))
    receipt_photo: Mapped[str | None] = mapped_column(String(200))  # private-bucket key
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orgs.id"))
    resolution_note: Mapped[str | None] = mapped_column(String(1000))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # deadline push
    # Set at accept, shown only to the recipient; the donor enters it to mark pickup (PLAN R8).
    handover_code: Mapped[str | None] = mapped_column(String(4))
    handover_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class OrderEvent(Base):
    """One status change of an order, written by app/services/orders.transition only."""

    __tablename__ = "order_events"
    __table_args__ = (CheckConstraint(f"actor_kind IN {ORDER_ACTORS}", name="actor_kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_kind: Mapped[str] = mapped_column(String(10))
    from_status: Mapped[str | None] = mapped_column(String(16))  # None when the order is created
    to_status: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class Rating(Base):
    """One side's rating of the other after an order ends (PLAN T1). Tags: app/schemas/orders."""

    __tablename__ = "ratings"
    __table_args__ = (
        CheckConstraint("stars BETWEEN 1 AND 5", name="stars"),
        UniqueConstraint("order_id", "rater_org_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    rater_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"))
    ratee_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"), index=True)
    stars: Mapped[int] = mapped_column(SmallInteger)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list, server_default="{}")
    comment: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FeeEntry(Base):
    """One completed sale, billed monthly to the selling restaurant (PLAN §1.6, Phase 8)."""

    __tablename__ = "fee_ledger"
    __table_args__ = (
        Index("ix_fee_ledger_org_month", "org_id", "invoice_month"),
        Index("ix_fee_ledger_invoice_month", "invoice_month"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"))  # the seller, who's invoiced
    food_value: Mapped[int]  # whole taka: billable qty x unit price, transport excluded
    fee_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))  # snapshot of the rate at the time
    fee_amount: Mapped[int]  # whole taka
    invoice_month: Mapped[str] = mapped_column(String(7))  # YYYY-MM in Dhaka time
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


INVOICE_STATUSES = ("open", "issued", "paid", "void")


class Invoice(Base):
    """Monthly snapshot of one restaurant's fee ledger, issued by the monthly-invoices job.
    The ledger stays the source of truth; fees recorded later land in a later month."""

    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint(f"status IN {INVOICE_STATUSES}", name="status"),
        UniqueConstraint("org_id", "month"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id"))
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM, Dhaka time
    total_food_value: Mapped[int]  # taka
    total_fee: Mapped[int]  # taka
    status: Mapped[str] = mapped_column(String(8), default="issued")
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_ref: Mapped[str | None] = mapped_column(String(100))  # bKash trx id, receipt no.
    paid_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    voided_reason: Mapped[str | None] = mapped_column(String(500))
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
    __table_args__ = (
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_created_at", "created_at"),  # purge
        Index("ix_notifications_unread", "user_id", postgresql_where="read_at IS NULL"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


OUTBOX_CHANNELS = ("push", "email")


class NotifyOutbox(Base):
    """One delivery (push or email) of a bell notification. Written in the caller's transaction,
    sent right after commit, retried by the notify-drain job (app/services/notify.py)."""

    __tablename__ = "notify_outbox"
    __table_args__ = (
        CheckConstraint(f"channel IN {OUTBOX_CHANNELS}", name="channel"),
        Index("ix_notify_outbox_due", "next_attempt_at", postgresql_where="sent_at IS NULL"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    notification_id: Mapped[int] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(5))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(200))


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
