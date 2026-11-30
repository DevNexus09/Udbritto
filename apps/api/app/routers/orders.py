"""Order lifecycle (PLAN §1). Every transition is checked here against the caller's side and
applied by app/services/orders.transition (event log + notification).

requested → accepted → transport_agreed → ready_for_pickup → picked_up → completed | disputed
     ↘ declined     ↘ cancelled (either side, with a reason, any time before pickup)
The order-lifecycle job adds: requested → expired, accepted… → no_show, picked_up → completed.
"""

import secrets
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, get_args

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import get_settings
from app.db import get_session
from app.deps import current_user, is_admin, trading_org
from app.idempotency import idempotency_key, remember, replay
from app.models import (
    Listing,
    Need,
    Notification,
    Order,
    OrderEvent,
    OrderMessage,
    Org,
    Rating,
    User,
)
from app.qty import check_qty, to_step
from app.schemas.listings import MAX_PHOTO_BYTES, PhotoContentType
from app.schemas.orders import (
    DONOR_TAGS,
    RECIPIENT_TAGS,
    AcceptIn,
    Contact,
    DeclineIn,
    GroupOrderIn,
    MessageIn,
    MessageOut,
    NoShowIn,
    OrderDetailOut,
    OrderEventOut,
    OrderIn,
    OrderOut,
    Party,
    PhotoUploadIn,
    PhotoUploadOut,
    PickupIn,
    RatingIn,
    ReasonIn,
    ReceiveIn,
    Side,
    TransportAcceptIn,
    TransportIn,
)
from app.services.auth import AuthError, normalize_phone
from app.services.fees import record_fee
from app.services.needs import sync_need
from app.services.notify import enqueue, send_queued
from app.services.orders import LIVE, release, tell, transition
from app.services.storage import confirm, presign_doc_upload, presign_doc_view
from app.services.trust import recompute

router = APIRouter(prefix="/orders", tags=["orders"])

CANCELLABLE = {"requested", "accepted", "transport_agreed", "ready_for_pickup"}
SHORTFALL = Decimal("0.9")  # received below 90% of accepted (rounded to the unit step) → dispute


def _now() -> datetime:
    return datetime.now(UTC)


Donor = aliased(Org)
Recipient = aliased(Org)


def base_out(
    order: Order, listing: Listing, donor: Org, recipient: Org, side: Side
) -> dict[str, Any]:
    return {
        **{c: getattr(order, c) for c in OrderOut.model_fields if hasattr(order, c)},
        "listing_title": order.title_snapshot,
        "kind": listing.kind,
        "unit": order.unit_snapshot,
        "deadline": listing.deadline,
        "donor_org_id": donor.id,
        "donor_name_bn": donor.name_bn,
        "recipient_name_bn": recipient.name_bn,
        "recipient_trust_score": recipient.trust_score,
        "recipient_ratings_count": recipient.ratings_count,
        "handover_code": order.handover_code if side == "recipient" else None,
        "side": side,
    }


def _contact(org: Org) -> Contact:
    phones = [p for p in (org.contact_phone, org.contact_phone_alt) if p]
    return Contact(
        name_bn=org.name_bn, address=org.address, lat=org.lat, lng=org.lng, phones=phones
    )


async def _get[T](db: AsyncSession, model: type[T], key: object) -> T:
    obj = await db.get(model, key)
    if obj is None:
        raise HTTPException(404, "not_found")
    return obj


async def detail(db: AsyncSession, order: Order, side: Side) -> OrderDetailOut:
    listing = await _get(db, Listing, order.listing_id)
    donor = await _get(db, Org, listing.org_id)
    recipient = await _get(db, Org, order.recipient_org_id)
    reveal = side == "admin" or order.status in LIVE  # closed orders hide phones and pins
    events = (
        await db.scalars(
            select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.id)
        )
    ).all()
    rater = donor.id if side == "donor" else recipient.id if side == "recipient" else None
    mine = await db.scalar(
        select(Rating.stars).where(Rating.order_id == order.id, Rating.rater_org_id == rater)
    )
    return OrderDetailOut(
        **base_out(order, listing, donor, recipient, side),
        donor_contact=_contact(donor) if reveal else None,
        recipient_contact=_contact(recipient) if reveal else None,
        receipt_photo_url=presign_doc_view(order.receipt_photo) if order.receipt_photo else None,
        events=[OrderEventOut.model_validate(e) for e in events],
        my_rating=mine,
        can_rate=rater is not None and mine is None and _rating_open(order, events),
    )


RATEABLE = {"completed", "resolved", "no_show"}
RATING_WINDOW = timedelta(days=7)


def _rating_open(order: Order, events: Sequence[OrderEvent]) -> bool:
    """Rateable within 7 days of the order ending."""
    if order.status not in RATEABLE:
        return False
    ended = max((e.at for e in events if e.to_status == order.status), default=None)
    return ended is not None and _now() - ended <= RATING_WINDOW


async def _side(db: AsyncSession, order: Order, org_id: uuid.UUID | None) -> Party | None:
    if org_id is None:
        return None
    if org_id == order.recipient_org_id:
        return "recipient"
    donor_id = await db.scalar(select(Listing.org_id).where(Listing.id == order.listing_id))
    return "donor" if org_id == donor_id else None


async def _load(db: AsyncSession, order_id: uuid.UUID, org_id: uuid.UUID) -> tuple[Order, Party]:
    """The order, row-locked for a transition, and the caller's side. 404 for non-parties."""
    order = await db.get(Order, order_id, with_for_update=True)
    side = await _side(db, order, org_id) if order else None
    if order is None or side is None:
        raise HTTPException(404, "not_found")
    return order, side


async def _view(db: AsyncSession, order_id: uuid.UUID, user: User) -> tuple[Order, Side]:
    """Read access: either party, or an admin."""
    order = await db.get(Order, order_id)
    side: Side | None = await _side(db, order, user.org_id) if order else None
    if order is not None and side is None and is_admin(user):
        side = "admin"
    if order is None or side is None:
        raise HTTPException(404, "not_found")
    return order, side


def _require(order: Order, side: Side, allowed_sides: set[str], statuses: set[str]) -> None:
    if side not in allowed_sides:
        raise HTTPException(403, "wrong_side")
    if order.status not in statuses:
        raise HTTPException(409, "invalid_transition")


async def _fulfilled(db: AsyncSession, need: Need | None) -> None:
    """Tell a need's org it's now covered (`need` as returned by sync_need). Before commit."""
    if need is not None:
        await enqueue(db, [need.org_id], "need_fulfilled", {"what": need.what})


async def _claim(
    db: AsyncSession, org: Org, user: User, body: OrderIn, group_id: uuid.UUID | None
) -> Order:
    """Claim portions and add the order. The caller commits, so a group is all-or-nothing."""
    row = (
        await db.execute(
            select(Listing, Org)
            .join(Org, Org.id == Listing.org_id)
            .where(Listing.id == body.listing_id, Org.verification_status == "approved")
        )
    ).first()
    if row is None:
        raise HTTPException(404, "not_found")
    listing, donor = row
    if donor.id == org.id:
        raise HTTPException(422, "own_listing")
    if org.request_blocked_until and org.request_blocked_until > _now():
        raise HTTPException(403, "requests_blocked")  # repeated no-shows (PLAN T3)
    if listing.kind == "cooked_meal" and org.type == "restaurant":
        raise HTTPException(403, "not_eligible")  # cooked meals go to NGOs/kitchens only
    check_qty(listing.unit, body.qty)
    if body.need_id is not None:
        need = await db.get(Need, body.need_id)
        if need is None or need.org_id != org.id or need.status != "open":
            raise HTTPException(409, "need_not_open")
        if need.window_end <= _now():
            raise HTTPException(409, "need_not_open")
    # Atomic claim: two requests for the last portions can't both pass this WHERE.
    claimed = await db.scalar(
        update(Listing)
        .where(
            Listing.id == listing.id,
            Listing.status == "active",
            Listing.deadline > _now(),
            Listing.qty_remaining >= body.qty,
        )
        .values(qty_remaining=Listing.qty_remaining - body.qty)
        .returning(Listing.price_per_unit)
    )
    if claimed is None:
        raise HTTPException(409, "not_enough_left")
    order = Order(
        id=uuid.uuid4(),
        listing_id=listing.id,
        recipient_org_id=org.id,
        group_id=group_id,
        need_id=body.need_id,
        created_by=user.id,
        qty_requested=body.qty,
        unit_price=claimed,
        title_snapshot=listing.title_bn,
        unit_snapshot=listing.unit,
    )
    db.add(order)
    await transition(db, order, "requested", "recipient", user.id)
    return order


@router.post("", status_code=201, response_model=OrderDetailOut)
async def request_order(
    body: OrderIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
    key: str | None = Depends(idempotency_key),
) -> OrderDetailOut | JSONResponse:
    if (stored := await replay(db, user.id, key)) is not None:
        return stored
    order = await _claim(db, org, user, body, None)
    await db.flush()
    await db.refresh(order)
    out = await detail(db, order, "recipient")
    remember(db, user.id, key, 201, out)
    await db.commit()
    await send_queued(db)
    return out


@router.post("/group", status_code=201, response_model=list[OrderDetailOut])
async def request_group(
    body: GroupOrderIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
    key: str | None = Depends(idempotency_key),
) -> list[OrderDetailOut] | JSONResponse:
    """One tap from a suggested match. Each restaurant then accepts its own part."""
    if len({i.listing_id for i in body.items}) != len(body.items):
        raise HTTPException(422, "duplicate_listing")
    if (stored := await replay(db, user.id, key)) is not None:
        return stored
    group_id = uuid.uuid4() if len(body.items) > 1 else None
    # An error on the second claim rolls back the first: nothing is committed until both pass.
    # Claim (row-lock) listings in id order so [A,B] and [B,A] in parallel can't deadlock.
    by_id = {
        i.listing_id: await _claim(db, org, user, i, group_id)
        for i in sorted(body.items, key=lambda i: i.listing_id)
    }
    orders = [by_id[i.listing_id] for i in body.items]  # response keeps the request's order
    await db.flush()
    out = []
    for o in orders:
        await db.refresh(o)
        out.append(await detail(db, o, "recipient"))
    remember(db, user.id, key, 201, out)
    await db.commit()
    await send_queued(db)
    return out


@router.get("")
async def my_orders(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[OrderOut]:
    """Orders where the caller's org is the donor or the recipient, newest first."""
    if user.org_id is None:
        return []
    q = (
        select(Order, Listing, Donor, Recipient)
        .join(Listing, Listing.id == Order.listing_id)
        .join(Donor, Donor.id == Listing.org_id)
        .join(Recipient, Recipient.id == Order.recipient_org_id)
        .where(or_(Order.recipient_org_id == user.org_id, Listing.org_id == user.org_id))
        .order_by(Order.created_at.desc())
        .limit(200)
    )
    return [
        OrderOut(
            **base_out(o, li, d, r, "recipient" if r.id == user.org_id else "donor"),
        )
        for o, li, d, r in (await db.execute(q)).all()
    ]


@router.get("/{order_id}")
async def get_order(
    order_id: uuid.UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> OrderDetailOut:
    order, side = await _view(db, order_id, user)
    return await detail(db, order, side)


@router.post("/{order_id}/accept")
async def accept(
    order_id: uuid.UUID,
    body: AcceptIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor"}, {"requested"})
    check_qty(order.unit_snapshot, body.qty)
    if body.qty > order.qty_requested:
        raise HTTPException(422, "qty_above_requested")
    listing = await _get(db, Listing, order.listing_id)
    if listing.status != "active" or listing.deadline <= _now():
        raise HTTPException(409, "listing_closed")
    if body.qty < order.qty_requested:  # partial: the rest goes back on the listing
        await db.execute(
            update(Listing)
            .where(Listing.id == listing.id)
            .values(qty_remaining=Listing.qty_remaining + order.qty_requested - body.qty)
        )
    order.qty_accepted = body.qty
    order.accepted_at = _now()
    order.handover_code = f"{secrets.randbelow(10_000):04d}"
    await transition(db, order, "accepted", side, user.id, {"qty": str(body.qty)})
    await _fulfilled(db, await sync_need(db, order.need_id))
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


@router.post("/{order_id}/decline")
async def decline(
    order_id: uuid.UUID,
    body: DeclineIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor"}, {"requested"})
    await release(db, order)
    order.cancel_reason = body.reason
    await transition(db, order, "declined", side, user.id, {"reason": body.reason})
    await sync_need(db, order.need_id)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


@router.post("/{order_id}/cancel")
async def cancel(
    order_id: uuid.UUID,
    body: ReasonIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order, side = await _load(db, order_id, org.id)
    # A donor turns down a fresh request with decline, not cancel.
    sides = {"recipient"} if order.status == "requested" else {"donor", "recipient"}
    _require(order, side, sides, CANCELLABLE)
    await release(db, order)
    order.cancel_reason = body.reason
    order.cancelled_by = org.id
    await transition(db, order, "cancelled", side, user.id, {"reason": body.reason})
    await sync_need(db, order.need_id)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


@router.post("/{order_id}/transport")
async def propose_transport(
    order_id: uuid.UUID,
    body: TransportIn,
    org: Org = Depends(trading_org),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    """Either side proposes (or counter-proposes) mode and cost; the other side accepts."""
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor", "recipient"}, {"accepted"})
    try:
        phone = normalize_phone(body.rider_phone) if body.rider_phone else None
    except AuthError as e:
        raise HTTPException(422, "invalid_phone") from e
    order.transport_mode = body.mode
    order.transport_cost = body.cost
    order.rider_name = body.rider_name
    order.rider_phone = phone
    order.transport_proposed_by = org.id
    order.transport_proposed_at = _now()
    order.transport_version += 1
    await tell(db, order, "transport_proposed", side)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


@router.post("/{order_id}/transport/accept")
async def accept_transport(
    order_id: uuid.UUID,
    body: TransportAcceptIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor", "recipient"}, {"accepted"})
    if order.transport_proposed_by is None:
        raise HTTPException(409, "no_proposal")
    if order.transport_proposed_by == org.id:
        raise HTTPException(409, "own_proposal")
    if body.version != order.transport_version:  # a counter-offer landed after the user looked
        raise HTTPException(409, "proposal_changed")
    order.transport_agreed_at = _now()
    data = {"mode": order.transport_mode, "cost": order.transport_cost}
    await transition(db, order, "transport_agreed", side, user.id, data)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


@router.post("/{order_id}/ready")
async def ready(
    order_id: uuid.UUID,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor"}, {"transport_agreed"})
    await transition(db, order, "ready_for_pickup", side, user.id)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


HANDOVER_TRIES = 5


@router.post("/{order_id}/picked-up")
async def picked_up(
    order_id: uuid.UUID,
    body: PickupIn | None = None,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    """The recipient confirms pickup directly; the donor needs the code the rider shows."""
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor", "recipient"}, {"ready_for_pickup"})
    if side == "donor" and order.handover_code:  # orders accepted before R8 have none
        if order.handover_attempts >= HANDOVER_TRIES:
            raise HTTPException(423, "handover_locked")
        code = body.code if body else None
        # compare_digest raises on non-ASCII str (e.g. Bangla digits): reject those first.
        if not code or not code.isascii() or not secrets.compare_digest(code, order.handover_code):
            order.handover_attempts += 1
            await db.commit()
            raise HTTPException(400, "handover_code_invalid")
    order.picked_up_at = _now()
    await transition(db, order, "picked_up", side, user.id)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


@router.post("/{order_id}/photo", status_code=201)
async def receipt_photo_upload(
    order_id: uuid.UUID,
    body: PhotoUploadIn,
    org: Org = Depends(trading_org),
    db: AsyncSession = Depends(get_session),
) -> PhotoUploadOut:
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"recipient"}, {"picked_up"})
    ext = "webp" if body.content_type == "image/webp" else "jpg"
    key = f"orders/{order.id}/{uuid.uuid4()}.{ext}"
    return PhotoUploadOut(key=key, upload_url=presign_doc_upload(key, body.content_type, body.size))


@router.post("/{order_id}/receive")
async def receive(
    order_id: uuid.UUID,
    body: ReceiveIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"recipient"}, {"picked_up"})
    check_qty(order.unit_snapshot, body.qty_received, allow_zero=True)
    if order.qty_accepted is None or body.qty_received > order.qty_accepted:
        raise HTTPException(422, "qty_above_accepted")
    if body.photo and (not body.photo.startswith(f"orders/{order.id}/") or ".." in body.photo):
        raise HTTPException(422, "invalid_photo")
    if body.photo:  # it must really be uploaded, small, and an image
        types = set(get_args(PhotoContentType))
        await confirm(get_settings().r2_docs_bucket, body.photo, MAX_PHOTO_BYTES, types)
    order.qty_received = body.qty_received
    order.condition = body.condition
    order.receipt_photo = body.photo
    order.received_at = _now()
    short = body.qty_received < to_step(order.unit_snapshot, SHORTFALL * order.qty_accepted)
    to = "disputed" if short or body.condition == "unsafe" else "completed"
    data = {"qty_received": str(body.qty_received), "condition": body.condition}
    await transition(db, order, to, side, user.id, data)
    if to == "completed":  # disputed sales are billed when the admin resolves them
        await record_fee(db, order, await _get(db, Listing, order.listing_id), body.qty_received)
    await db.commit()
    await send_queued(db)
    return await detail(db, order, side)


NO_SHOW_OVERRIDE = timedelta(hours=24)


@router.post("/{order_id}/no-show")
async def set_no_show(
    order_id: uuid.UUID,
    body: NoShowIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    """The job blames the recipient for a missed pickup; within 24 h the donor can record that
    the failure was theirs instead (it counts against the donor in no-show metrics)."""
    order, side = await _load(db, order_id, org.id)
    _require(order, side, {"donor"}, {"no_show"})
    since = await db.scalar(
        select(OrderEvent.at)
        .where(OrderEvent.order_id == order.id, OrderEvent.to_status == "no_show")
        .order_by(OrderEvent.id)
        .limit(1)
    )
    if since is None or _now() - since > NO_SHOW_OVERRIDE:
        raise HTTPException(409, "too_late")
    if body.party != order.no_show_by:
        db.add(
            OrderEvent(
                order_id=order.id,
                actor_kind=side,
                actor_user_id=user.id,
                from_status="no_show",
                to_status="no_show",
                data={"by": body.party},
            )
        )
        order.no_show_by = body.party
        now = _now()
        await recompute(db, order.recipient_org_id, now, block=body.party == "recipient")
        await recompute(db, org.id, now)
        await db.commit()
    return await detail(db, order, side)


@router.post("/{order_id}/rating", status_code=201)
async def rate(
    order_id: uuid.UUID,
    body: RatingIn,
    org: Org = Depends(trading_org),
    db: AsyncSession = Depends(get_session),
) -> OrderDetailOut:
    """One rating per side, within 7 days of the order ending (PLAN T2)."""
    order, side = await _load(db, order_id, org.id)
    if order.status not in RATEABLE:
        raise HTTPException(409, "invalid_transition")
    events = (await db.scalars(select(OrderEvent).where(OrderEvent.order_id == order.id))).all()
    if not _rating_open(order, events):
        raise HTTPException(409, "rating_window_closed")
    if not set(body.tags) <= (RECIPIENT_TAGS if side == "donor" else DONOR_TAGS):
        raise HTTPException(422, "invalid_tag")
    done = await db.scalar(
        select(Rating.id).where(Rating.order_id == order.id, Rating.rater_org_id == org.id)
    )
    if done is not None:  # the order row lock serialises two raters from the same org
        raise HTTPException(409, "already_rated")
    ratee = order.recipient_org_id
    if side == "recipient":
        ratee = (await _get(db, Listing, order.listing_id)).org_id
    db.add(
        Rating(
            order_id=order.id,
            rater_org_id=org.id,
            ratee_org_id=ratee,
            stars=body.stars,
            tags=sorted(set(body.tags)),
            comment=body.comment,
        )
    )
    await db.flush()
    await recompute(db, ratee, _now())
    await db.commit()
    return await detail(db, order, side)


@router.get("/{order_id}/messages")
async def messages(
    order_id: uuid.UUID,
    after: int = 0,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> list[MessageOut]:
    """Polled every 15 s by the order page. shortcut: polling, upgrade to websockets if busy."""
    order, _ = await _view(db, order_id, user)
    q = (
        select(OrderMessage)
        .where(OrderMessage.order_id == order_id, OrderMessage.id > after)
        .order_by(OrderMessage.id)
        .limit(200)
    )
    return [
        MessageOut(
            id=m.id,
            side="recipient" if m.org_id == order.recipient_org_id else "donor",
            body=m.body,
            created_at=m.created_at,
        )
        for m in (await db.scalars(q)).all()
    ]


@router.post("/{order_id}/messages", status_code=201)
async def post_message(
    order_id: uuid.UUID,
    body: MessageIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> MessageOut:
    order, side = await _load(db, order_id, org.id)
    msg = OrderMessage(order_id=order.id, org_id=org.id, user_id=user.id, body=body.body)
    db.add(msg)
    # At most one order_message alert per order per 5 min to the other side.
    recent = await db.scalar(
        select(
            exists().where(
                Notification.type == "order_message",
                Notification.payload["order_id"].astext == str(order.id),
                Notification.created_at > _now() - MESSAGE_ALERT_EVERY,
                Notification.user_id == User.id,
                User.org_id != org.id,
            )
        )
    )
    if not recent:
        await tell(db, order, "order_message", side)
    await db.commit()
    await send_queued(db)
    await db.refresh(msg)
    return MessageOut(id=msg.id, side=side, body=msg.body, created_at=msg.created_at)


MESSAGE_ALERT_EVERY = timedelta(minutes=5)
