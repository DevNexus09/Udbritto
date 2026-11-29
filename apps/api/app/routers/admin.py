import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import admin_user
from app.models import (
    AuditLog,
    Listing,
    Order,
    Org,
    SafetyRule,
    TransportRate,
    User,
    VerificationDoc,
)
from app.routers.orders import Donor, Recipient, base_out, detail
from app.schemas.listings import SafetyRuleIn, TransportRateIn
from app.schemas.orders import OrderDetailOut, OrderOut, OrderStatus, ResolveIn
from app.schemas.orgs import AdminDocOut, AdminOrgOut, DocOut, OrgOut, OrgStatus, ReviewIn
from app.services.safety_rules import DEFAULT_HOURS
from app.services.storage import presign_doc_view
from app.services.transport import DEFAULT_RATES

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_user)])

# action -> (statuses it may start from, resulting status)
TRANSITIONS: dict[str, tuple[set[str], str]] = {
    "approve": ({"pending", "rejected", "suspended"}, "approved"),
    "reject": ({"pending"}, "rejected"),
    "suspend": ({"approved"}, "suspended"),
}


@router.get("/orgs")
async def list_orgs(
    status: OrgStatus = "pending", db: AsyncSession = Depends(get_session)
) -> list[OrgOut]:
    q = select(Org).where(Org.verification_status == status).order_by(Org.created_at).limit(200)
    return [OrgOut.model_validate(o) for o in (await db.scalars(q)).all()]


@router.get("/orgs/{org_id}")
async def get_org(org_id: uuid.UUID, db: AsyncSession = Depends(get_session)) -> AdminOrgOut:
    org = await db.get(Org, org_id)
    if org is None:
        raise HTTPException(404, "not_found")
    docs = await db.scalars(
        select(VerificationDoc).where(VerificationDoc.org_id == org_id).order_by(VerificationDoc.id)
    )
    phones = await db.scalars(select(User.phone).where(User.org_id == org_id))
    return AdminOrgOut(
        org=OrgOut.model_validate(org),
        docs=[
            AdminDocOut(
                **DocOut.model_validate(d).model_dump(), url=presign_doc_view(d.storage_key)
            )
            for d in docs
        ],
        member_phones=list(phones),
    )


@router.post("/orgs/{org_id}/review")
async def review_org(
    org_id: uuid.UUID,
    body: ReviewIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> OrgOut:
    org = await db.get(Org, org_id, with_for_update=True)
    if org is None:
        raise HTTPException(404, "not_found")
    allowed_from, to = TRANSITIONS[body.action]
    if org.verification_status not in allowed_from:
        raise HTTPException(409, "invalid_transition")
    if body.action != "approve" and not (body.note and body.note.strip()):
        raise HTTPException(422, "note_required")  # the org needs to know what to fix

    before = org.verification_status
    org.verification_status, org.review_note, org.reviewed_at = to, body.note, datetime.now(UTC)
    db.add(
        AuditLog(
            actor_id=admin.id,
            action=f"org.{body.action}",
            entity_id=str(org.id),
            detail={"from": before, "to": to, "note": body.note},
        )
    )
    await db.commit()
    return OrgOut.model_validate(org)


@router.patch("/safety-rules/{storage}")
async def edit_safety_rule(
    storage: str,
    body: SafetyRuleIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> dict[str, int]:
    if storage not in DEFAULT_HOURS:
        raise HTTPException(404, "not_found")
    rule = await db.get(SafetyRule, storage, with_for_update=True)
    before = rule.max_hours if rule else DEFAULT_HOURS[storage]
    if rule is None:
        rule = SafetyRule(storage=storage, max_hours=body.max_hours)
        db.add(rule)
    rule.max_hours = body.max_hours
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="safety_rule.edit",
            entity_id=storage,
            detail={"from": before, "to": body.max_hours},
        )
    )
    await db.commit()
    return {storage: body.max_hours}


@router.patch("/transport-rates/{mode}")
async def edit_transport_rate(
    mode: str,
    body: TransportRateIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> TransportRateIn:
    if mode not in DEFAULT_RATES:
        raise HTTPException(404, "not_found")
    rate = await db.get(TransportRate, mode, with_for_update=True)
    before = (rate.base, rate.per_km, rate.kmh) if rate else DEFAULT_RATES[mode]
    if rate is None:
        rate = TransportRate(mode=mode)
        db.add(rate)
    rate.base, rate.per_km, rate.kmh = body.base, body.per_km, body.kmh
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="transport_rate.edit",
            entity_id=mode,
            detail={"from": list(before), "to": [body.base, body.per_km, body.kmh]},
        )
    )
    await db.commit()
    return body


@router.get("/orders")
async def list_orders(
    status: OrderStatus = "disputed", db: AsyncSession = Depends(get_session)
) -> list[OrderOut]:
    q = (
        select(Order, Listing, Donor, Recipient)
        .join(Listing, Listing.id == Order.listing_id)
        .join(Donor, Donor.id == Listing.org_id)
        .join(Recipient, Recipient.id == Order.recipient_org_id)
        .where(Order.status == status)
        .order_by(Order.created_at)
        .limit(200)
    )
    return [OrderOut(**base_out(*row, "admin")) for row in (await db.execute(q)).all()]


@router.post("/orders/{order_id}/resolve")
async def resolve_dispute(
    order_id: uuid.UUID,
    body: ResolveIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order = await db.get(Order, order_id, with_for_update=True)
    if order is None:
        raise HTTPException(404, "not_found")
    if order.status != "disputed":
        raise HTTPException(409, "invalid_transition")
    order.status = "resolved"
    order.resolution_note = body.note
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="order.resolve",
            entity_id=str(order.id),
            detail={"note": body.note, "qty_received": order.qty_received},
        )
    )
    await db.commit()
    return await detail(db, order, "admin")
