import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import admin_user
from app.models import (
    AuditLog,
    FeeEntry,
    Invoice,
    Listing,
    Order,
    Org,
    Rating,
    ReliefZone,
    SafetyRule,
    TransportRate,
    User,
    VerificationDoc,
)
from app.pagination import Page, PageParams, page_params, paginate, paginate_rows
from app.qty import check_qty
from app.routers.fees import Month, invoice_csv, invoice_totals
from app.routers.listings import _out as listing_out
from app.routers.listings import close_listing
from app.routers.orders import CANCELLABLE, Donor, Recipient, _get, base_out, detail
from app.routers.orgs import trust_out
from app.schemas.admin import AdminReasonIn, AdminUserOut, AuditOut
from app.schemas.auth import AdminFlagIn
from app.schemas.fees import InvoiceOut, InvoiceReasonIn, MetricsOut, NoShowOrg, PaidIn
from app.schemas.listings import ListingOut, SafetyRuleIn, TransportRateIn
from app.schemas.orders import OrderDetailOut, OrderOut, OrderStatus, ResolveIn
from app.schemas.orgs import (
    AdminDocOut,
    AdminOrgOut,
    DocOut,
    MemberOut,
    OrgOut,
    OrgStatus,
    ReviewIn,
)
from app.schemas.relief import ReliefZoneIn, ReliefZoneOut
from app.services.auth import AuthError, revoke_user_families, send_password_reset
from app.services.fees import record_fee
from app.services.needs import sync_need
from app.services.notify import enqueue, send_queued
from app.services.orders import release, transition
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


def _like(q: str) -> str:
    """An ILIKE pattern matching `q` anywhere, with its own % and _ taken literally."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _audit(admin: User, action: str, entity_id: object, **detail: Any) -> AuditLog:
    return AuditLog(actor_id=admin.id, action=action, entity_id=str(entity_id), detail=detail)


@router.get("/users")
async def list_users(
    q: str | None = Query(None, max_length=100),
    p: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_session),
) -> Page[AdminUserOut]:
    """Newest first; `q` matches username, email, name or phone (PLAN AD1)."""
    stmt = select(User)
    if q and q.strip():
        like = _like(q.strip())
        name = User.first_name + " " + User.last_name
        stmt = stmt.where(
            or_(
                User.username.ilike(like),
                User.email.ilike(like),
                name.ilike(like),
                User.phone.ilike(like),
            )
        )
    got = await paginate(db, stmt, User, p)
    org_ids = {u.org_id for u in got.items if u.org_id}
    names = dict((await db.execute(select(Org.id, Org.name_bn).where(Org.id.in_(org_ids)))).all())
    items = [
        AdminUserOut.model_validate(u).model_copy(update={"org_name_bn": names.get(u.org_id)})
        for u in got.items
    ]
    return Page(items=items, next_cursor=got.next_cursor)


async def _target(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id, with_for_update=True)
    if user is None or user.deleted_at is not None:
        raise HTTPException(404, "not_found")
    return user


@router.post("/users/{user_id}/suspend")
async def suspend_user(
    user_id: uuid.UUID,
    body: AdminReasonIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> AdminUserOut:
    """Blocks login and every live session at once. Admins must be demoted first."""
    user = await _target(db, user_id)
    if user.is_admin:
        raise HTTPException(409, "admin_target")
    if user.suspended_at is None:
        user.suspended_at, user.suspend_reason = datetime.now(UTC), body.reason
        await revoke_user_families(db, user.id)
        db.add(_audit(admin, "user.suspend", user.id, reason=body.reason))
        await db.commit()
    return AdminUserOut.model_validate(user)


@router.post("/users/{user_id}/unsuspend")
async def unsuspend_user(
    user_id: uuid.UUID, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_session)
) -> AdminUserOut:
    user = await _target(db, user_id)
    if user.suspended_at is not None:
        user.suspended_at, user.suspend_reason = None, None
        db.add(_audit(admin, "user.unsuspend", user.id))
        await db.commit()
    return AdminUserOut.model_validate(user)


@router.post("/users/{user_id}/password-reset", status_code=202)
async def reset_user_password(
    user_id: uuid.UUID, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_session)
) -> None:
    """Email the user a reset link; the admin never sees or sets the password."""
    user = await _target(db, user_id)
    try:
        await send_password_reset(db, user)
    except AuthError as e:
        raise HTTPException(e.status, e.code) from e
    db.add(_audit(admin, "user.password_reset", user.id))
    await db.commit()


@router.get("/audit")
async def audit_log(
    actor: uuid.UUID | None = None,
    entity: str | None = Query(None, max_length=40),
    action: str | None = Query(None, max_length=40),
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = None,
    p: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_session),
) -> Page[AuditOut]:
    """Newest first. `action` matches a prefix, so `org.` lists every org action (PLAN AD3)."""
    stmt = select(AuditLog, User.username).outerjoin(User, User.id == AuditLog.actor_id)
    if actor:
        stmt = stmt.where(AuditLog.actor_id == actor)
    if entity:
        stmt = stmt.where(AuditLog.entity_id == entity)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action, autoescape=True))
    if from_:
        stmt = stmt.where(AuditLog.at >= from_)
    if to:
        stmt = stmt.where(AuditLog.at < to)
    got = await paginate_rows(db, stmt, AuditLog, p, at="at")
    items = [
        AuditOut.model_validate(a).model_copy(update={"actor_username": name})
        for a, name in got.items
    ]
    return Page(items=items, next_cursor=got.next_cursor)


@router.get("/orgs")
async def list_orgs(
    status: OrgStatus | Literal["all"] = "pending",
    q: str | None = Query(None, max_length=100),
    p: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_session),
) -> Page[OrgOut]:
    """Newest first; `q` matches the name, a contact phone or a member's username (PLAN O8)."""
    stmt = select(Org)
    if status != "all":
        stmt = stmt.where(Org.verification_status == status)
    if q and q.strip():
        like = _like(q.strip())
        member = select(User.id).where(User.org_id == Org.id, User.username.ilike(like)).exists()
        stmt = stmt.where(
            or_(
                Org.name_bn.ilike(like),
                Org.name_en.ilike(like),
                Org.contact_phone.ilike(like),
                Org.contact_phone_alt.ilike(like),
                member,
            )
        )
    got = await paginate(db, stmt, Org, p)
    return Page(items=[OrgOut.model_validate(o) for o in got.items], next_cursor=got.next_cursor)


@router.get("/orgs/{org_id}")
async def get_org(
    org_id: uuid.UUID, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_session)
) -> AdminOrgOut:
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
        trust=await trust_out(db, org.id, comments=True),
        members=await _members(db, admin, org.id),
    )


async def _members(db: AsyncSession, admin: User, org_id: uuid.UUID) -> list[MemberOut]:
    """Members with personal phones; every view is audited (PLAN AD4)."""
    q = (
        select(User)
        .where(User.org_id == org_id, User.deleted_at.is_(None))
        .order_by(User.created_at)
    )
    members = [MemberOut.model_validate(u) for u in (await db.scalars(q)).all()]
    db.add(_audit(admin, "org.view_members", org_id))
    await db.commit()
    return members


@router.post("/orgs/{org_id}/unblock")
async def unblock_org(
    org_id: uuid.UUID, admin: User = Depends(admin_user), db: AsyncSession = Depends(get_session)
) -> OrgOut:
    """Clear a no-show request block (PLAN T3); it stays clear until the next no-show."""
    org = await db.get(Org, org_id, with_for_update=True)
    if org is None:
        raise HTTPException(404, "not_found")
    until, org.request_blocked_until = org.request_blocked_until, None
    detail = {"was_until": until.isoformat() if until else None}
    db.add(AuditLog(actor_id=admin.id, action="org.unblock", entity_id=str(org.id), detail=detail))
    await db.commit()
    return OrgOut.model_validate(org)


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
    detail: dict[str, Any] = {"from": before, "to": to, "note": body.note}
    if to == "suspended":
        detail["cancelled"] = await _cancel_requested(db, org, admin)
    db.add(
        AuditLog(
            actor_id=admin.id, action=f"org.{body.action}", entity_id=str(org.id), detail=detail
        )
    )
    await enqueue(db, [org.id], "verification", {"status": to})
    await db.commit()
    await send_queued(db)
    return OrgOut.model_validate(org)


async def _cancel_requested(db: AsyncSession, org: Org, admin: User) -> list[str]:
    """Suspension cascade (PLAN O4): the org's not-yet-accepted orders, on either side, are
    cancelled and their portions released. Live orders stay: the counterparty can still cancel
    or receive them, and the order-lifecycle job closes whatever nobody moves."""
    orders = (
        await db.scalars(
            select(Order)
            .join(Listing, Listing.id == Order.listing_id)
            .where(
                Order.status == "requested",
                (Order.recipient_org_id == org.id) | (Listing.org_id == org.id),
            )
            .order_by(Order.id)
            .with_for_update(of=Order)
        )
    ).all()
    for o in orders:
        await release(db, o)
        o.cancel_reason = "org_suspended"
        o.cancelled_by = org.id
        await transition(db, o, "cancelled", "admin", admin.id, {"reason": "org_suspended"})
        await sync_need(db, o.need_id)
    return [str(o.id) for o in orders]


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
    status: OrderStatus = "disputed",
    p: PageParams = Depends(page_params),
    db: AsyncSession = Depends(get_session),
) -> Page[OrderOut]:
    q = (
        select(Order, Listing, Donor, Recipient)
        .join(Listing, Listing.id == Order.listing_id)
        .join(Donor, Donor.id == Listing.org_id)
        .join(Recipient, Recipient.id == Order.recipient_org_id)
        .where(Order.status == status)
    )
    got = await paginate_rows(db, q, Order, p)
    items = [OrderOut(**base_out(o, li, d, r, "admin")) for o, li, d, r in got.items]
    return Page(items=items, next_cursor=got.next_cursor)


@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: uuid.UUID,
    body: AdminReasonIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    """Force-cancel any order not yet picked up (PLAN AD2); both sides are told."""
    order = await db.get(Order, order_id, with_for_update=True)
    if order is None:
        raise HTTPException(404, "not_found")
    if order.status not in CANCELLABLE:
        raise HTTPException(409, "invalid_transition")
    await release(db, order)
    order.cancel_reason = body.reason
    await transition(db, order, "cancelled", "admin", admin.id, {"reason": body.reason})
    await sync_need(db, order.need_id)
    db.add(_audit(admin, "order.cancel", order.id, reason=body.reason))
    await db.commit()
    await send_queued(db)
    return await detail(db, order, "admin")


@router.post("/listings/{listing_id}/takedown")
async def takedown_listing(
    listing_id: uuid.UUID,
    body: AdminReasonIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> ListingOut:
    """Remove a listing and cancel every order not yet picked up (PLAN AD2)."""
    listing = await db.get(Listing, listing_id, with_for_update=True)
    if listing is None:
        raise HTTPException(404, "not_found")
    if listing.status == "withdrawn":
        raise HTTPException(409, "invalid_transition")
    orders = await close_listing(
        db, listing, tuple(CANCELLABLE), body.reason, "admin", admin.id, None
    )
    db.add(
        _audit(
            admin,
            "listing.takedown",
            listing.id,
            reason=body.reason,
            cancelled=[str(o.id) for o in orders],
        )
    )
    payload = {"title": listing.title_bn, "reason": body.reason}
    await enqueue(db, [listing.org_id], "listing_removed", payload)
    await db.commit()
    await send_queued(db)
    return listing_out(listing, datetime.now(UTC))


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
    order.resolution_note = body.note
    data = {"billable_qty": str(billable)}
    await transition(db, order, "resolved", "admin", admin.id, data)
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
    await send_queued(db)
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


# action -> (statuses it may start from, resulting status)
INVOICE_ACTIONS = {
    "paid": ({"issued"}, "paid"),
    "unpaid": ({"paid"}, "issued"),
    "void": ({"issued"}, "void"),
}


async def _invoice_action(
    db: AsyncSession, invoice_id: int, action: str, admin: User, detail: dict[str, Any]
) -> InvoiceOut:
    inv = await db.get(Invoice, invoice_id, with_for_update=True)
    if inv is None:
        raise HTTPException(404, "not_found")
    allowed_from, to = INVOICE_ACTIONS[action]
    if inv.status not in allowed_from:
        raise HTTPException(409, "invalid_transition")
    now = datetime.now(UTC) if to == "paid" else None
    before, inv.status = inv.status, to
    if action == "void":
        inv.voided_reason = detail["reason"]
    else:  # paid / unpaid: the ledger rows follow, so the CSV shows the same state
        inv.paid_at, inv.paid_by = now, admin.id if now else None
        inv.paid_ref = detail.get("paid_ref")
        await db.execute(
            update(FeeEntry)
            .where(FeeEntry.org_id == inv.org_id, FeeEntry.invoice_month == inv.month)
            .values(paid_at=now)
        )
    db.add(
        AuditLog(
            actor_id=admin.id,
            action=f"invoice.{action}",
            entity_id=str(inv.id),
            detail={"org_id": str(inv.org_id), "month": inv.month, "from": before, **detail},
        )
    )
    await db.commit()
    where = (FeeEntry.org_id == inv.org_id, FeeEntry.invoice_month == inv.month)
    return (await invoice_totals(db, *where))[0]


@router.post("/invoices/{invoice_id}/paid")
async def mark_paid(
    invoice_id: int,
    body: PaidIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> InvoiceOut:
    """Record that the restaurant paid (bKash/cash, off-platform)."""
    return await _invoice_action(db, invoice_id, "paid", admin, {"paid_ref": body.paid_ref})


@router.post("/invoices/{invoice_id}/unpaid")
async def mark_unpaid(
    invoice_id: int,
    body: InvoiceReasonIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> InvoiceOut:
    """Undo a payment recorded by mistake."""
    return await _invoice_action(db, invoice_id, "unpaid", admin, {"reason": body.reason})


@router.post("/invoices/{invoice_id}/void")
async def void_invoice(
    invoice_id: int,
    body: InvoiceReasonIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> InvoiceOut:
    return await _invoice_action(db, invoice_id, "void", admin, {"reason": body.reason})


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

    # Orders for listings posted since `since` are newer still: don't scan older ones (PLAN AD5).
    first_request = (
        select(Order.listing_id, func.min(Order.created_at).label("at"))
        .where(Order.created_at >= since)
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
            select(Order.status, Order.no_show_by, Listing.deadline, Order.recipient_org_id)
            .join(Listing, Listing.id == Order.listing_id)
            .where(Order.accepted_at >= since)
        )
    ).all()
    # Recipient no-shows: closed by the job, or still waiting past the deadline (job not run yet).
    no_show_orgs = Counter(
        r
        for s, by, dl, r in accepted
        if (s == "no_show" and by == "recipient") or (s in WAITING and dl < now)
    )
    repeat = [o for o, n in no_show_orgs.items() if n >= 2]
    rows = await db.execute(select(Org.id, Org.name_bn).where(Org.id.in_(repeat)))
    names = {org_id: name for org_id, name in rows.all()}
    disputes = await db.scalar(
        select(func.count()).where(
            Order.received_at >= since, Order.status.in_(("disputed", "resolved"))
        )
    )
    no_shows = sum(no_show_orgs.values())
    n_ratings, avg_stars = (
        await db.execute(
            select(func.count(), func.avg(Rating.stars)).where(Rating.created_at >= since)
        )
    ).one()
    blocked = await db.scalar(select(func.count()).where(Org.request_blocked_until > now))
    return MetricsOut(
        ratings=n_ratings,
        avg_stars=round(float(avg_stars), 2) if avg_stars is not None else None,
        blocked_orgs=blocked or 0,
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


@router.post("/relief-zones", status_code=201)
async def create_relief_zone(
    body: ReliefZoneIn,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> ReliefZoneOut:
    zone = ReliefZone(created_by=admin.id, **body.model_dump())
    db.add(zone)
    await db.flush()
    db.add(_audit(admin, "relief.create", zone.id, title=body.title_en, km=body.radius_km))
    await db.commit()
    await db.refresh(zone)
    return ReliefZoneOut.model_validate(zone)


@router.get("/relief-zones")
async def list_relief_zones(db: AsyncSession = Depends(get_session)) -> list[ReliefZoneOut]:
    q = select(ReliefZone).order_by(ReliefZone.created_at.desc()).limit(100)
    return [ReliefZoneOut.model_validate(z) for z in (await db.scalars(q)).all()]


@router.post("/relief-zones/{zone_id}/end")
async def end_relief_zone(
    zone_id: uuid.UUID,
    admin: User = Depends(admin_user),
    db: AsyncSession = Depends(get_session),
) -> ReliefZoneOut:
    zone = await db.get(ReliefZone, zone_id)
    if zone is None:
        raise HTTPException(404, "not_found")
    zone.active = False
    db.add(_audit(admin, "relief.end", zone.id))
    await db.commit()
    return ReliefZoneOut.model_validate(zone)
