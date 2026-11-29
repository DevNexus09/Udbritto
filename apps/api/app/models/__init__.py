import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, MetaData, String, func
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
    # Phase 4 adds a generated geography(Point) column + GiST index from these for ST_DWithin.
    lat: Mapped[float]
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
