import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import admin_user
from app.models import (
    AuditLog,
    FeeEntry,
    Listing,
    Order,
    Org,
    SafetyRule,
    TransportRate,
    User,
    VerificationDoc,
)
from app.qty import check_qty
from app.routers.fees import Month, invoice_csv, invoice_totals
from app.routers.orders import Donor, Recipient, _get, base_out, detail
from app.schemas.auth import AdminFlagIn
from app.schemas.fees import InvoiceOut, MetricsOut, NoShowOrg
from app.schemas.listings import SafetyRuleIn, TransportRateIn
from app.schemas.orders import OrderDetailOut, OrderOut, OrderStatus, ResolveIn
from app.schemas.orgs import AdminDocOut, AdminOrgOut, DocOut, OrgOut, OrgStatus, ReviewIn
from app.services.effects import after_commit
from app.services.fees import record_fee
from app.services.notify import notify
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


@router.post("/users/{user_id}/admin", status_code=204)
async def set_admin(
    user_id: uuid.UUID,
    body: AdminFlagIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> None:
    # Lock every admin row so two admins demoting each other can't leave nobody in charge.
    admins = set((await db.scalars(select(User.id).where(User.is_admin).with_for_update())).all())
    user = await db.get(User, user_id, with_for_update=True)
    if user is None or user.deleted_at is not None:
        raise HTTPException(404, "not_found")
    if user.is_admin == body.is_admin:
        return
    if not body.is_admin and admins == {user.id}:
        raise HTTPException(409, "last_admin")
    user.is_admin = body.is_admin
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="user.admin" if body.is_admin else "user.unadmin",
            entity_id=str(user.id),
            detail={},
        )
    )
    await db.commit()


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
        select(VerificationDoc)
        .where(VerificationDoc.org_id == org_id, VerificationDoc.uploaded)
        .order_by(VerificationDoc.id)
    )
    return AdminOrgOut(
        org=OrgOut.model_validate(org),
        docs=[
            AdminDocOut(
                **DocOut.model_validate(d).model_dump(), url=presign_doc_view(d.storage_key)
            )
            for d in docs
        ],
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
    if body.action == "approve" and not org.contact_phone:
        raise HTTPException(409, "contact_phone_required")  # counterparties must reach it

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
    await after_commit(notify(db, [org.id], "verification", {"status": to}))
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
    received = order.qty_received or Decimal(0)
    billable = received if body.billable_qty is None else body.billable_qty
    check_qty(order.unit_snapshot, billable, allow_zero=True)
    if billable > received:
        raise HTTPException(422, "billable_above_received")  # only what arrived is billable
    order.status = "resolved"
    order.resolution_note = body.note
    await record_fee(db, order, await _get(db, Listing, order.listing_id), billable)
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="order.resolve",
            entity_id=str(order.id),
            detail={
                "note": body.note,
                "qty_received": float(received),
                "billable_qty": float(billable),
            },
        )
    )
    await db.commit()
    return await detail(db, order, "admin")


@router.get("/invoices")
async def list_invoices(month: Month, db: AsyncSession = Depends(get_session)) -> list[InvoiceOut]:
    """Every restaurant's total for one month."""
    return await invoice_totals(db, FeeEntry.invoice_month == month)


@router.get("/invoices/{org_id}/{month}/csv")
async def org_invoice_csv(
    org_id: uuid.UUID, month: Month, db: AsyncSession = Depends(get_session)
) -> Response:
    return await invoice_csv(db, org_id, month)


@router.post("/invoices/{org_id}/{month}/paid")
async def mark_paid(
    org_id: uuid.UUID,
    month: Month,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> InvoiceOut:
    """Record that the restaurant paid this month's invoice (bKash/cash, off-platform)."""
    where = (FeeEntry.org_id == org_id, FeeEntry.invoice_month == month)
    rows = await db.execute(
        update(FeeEntry)
        .where(*where, FeeEntry.paid_at.is_(None))
        .values(paid_at=datetime.now(UTC))
        .returning(FeeEntry.fee_amount)
    )
    amounts = list(rows.scalars())
    if not amounts:
        raise HTTPException(404, "not_found")
    db.add(
        AuditLog(
            actor_id=admin.id,
            action="invoice.paid",
            entity_id=str(org_id),
            detail={"month": month, "rows": len(amounts), "fee": sum(amounts)},
        )
    )
    await db.commit()
    return (await invoice_totals(db, *where))[0]


AI_FIELDS = ("kind", "title_bn", "quantity", "unit", "price_per_unit", "storage", "deadline")
WAITING = ("accepted", "transport_agreed", "ready_for_pickup")


def _edited(listing: Listing, draft: dict[str, Any]) -> bool:
    for f in AI_FIELDS:
        want = draft.get(f)
        if f == "deadline" and want is not None:
            want = datetime.fromisoformat(want)
        if want != getattr(listing, f):
            return True
    return False


def _rate(n: int, of: int) -> float | None:
    return round(n / of, 3) if of else None


@router.get("/metrics")
async def metrics(
    days: int = Query(default=7, ge=1, le=365), db: AsyncSession = Depends(get_session)
) -> MetricsOut:
    """The weekly pilot numbers (PLAN Phase 10), over listings/orders from the last `days`."""
    now = datetime.now(UTC)
    since = now - timedelta(days=days)

    first_request = (
        select(Order.listing_id, func.min(Order.created_at).label("at"))
        .group_by(Order.listing_id)
        .subquery()
    )
    accepted_any = (
        select(Order.id).where(Order.listing_id == Listing.id, Order.accepted_at.is_not(None))
    ).exists()
    posted = (
        await db.execute(
            select(Listing, first_request.c.at, accepted_any, AuditLog.detail)
            .outerjoin(first_request, first_request.c.listing_id == Listing.id)
            .outerjoin(AuditLog, AuditLog.id == Listing.ai_parse_id)
            .where(Listing.created_at >= since)
        )
    ).all()
    claimed = [(li, at) for li, at, ok, _ in posted if ok]
    waits = [(at - li.created_at).total_seconds() / 60 for li, at in claimed if at]
    drafts = [(li, d["draft"]) for li, _, _, d in posted if d and "draft" in d]
    edited = sum(_edited(li, d) for li, d in drafts)

    accepted = (
        await db.execute(
            select(Order.status, Listing.deadline, Order.recipient_org_id)
            .join(Listing, Listing.id == Order.listing_id)
            .where(Order.accepted_at >= since)
        )
    ).all()
    no_show_orgs = Counter(r for s, dl, r in accepted if s in WAITING and dl < now)
    repeat = [o for o, n in no_show_orgs.items() if n >= 2]
    rows = await db.execute(select(Org.id, Org.name_bn).where(Org.id.in_(repeat)))
    names = {org_id: name for org_id, name in rows.all()}
    disputes = await db.scalar(
        select(func.count()).where(
            Order.received_at >= since, Order.status.in_(("disputed", "resolved"))
        )
    )
    no_shows = sum(no_show_orgs.values())
    return MetricsOut(
        days=days,
        listings_posted=len(posted),
        listings_claimed=len(claimed),
        claim_rate=_rate(len(claimed), len(posted)),
        median_minutes_to_claim=round(median(waits), 1) if waits else None,
        orders_accepted=len(accepted),
        no_shows=no_shows,
        no_show_rate=_rate(no_shows, len(accepted)),
        disputes=disputes or 0,
        ai_drafts=len(drafts),
        ai_edited=edited,
        ai_edit_rate=_rate(edited, len(drafts)),
        repeat_no_shows=sorted(
            (NoShowOrg(org_id=o, name_bn=names[o], no_shows=no_show_orgs[o]) for o in repeat),
            key=lambda x: -x.no_shows,
        ),
    )
