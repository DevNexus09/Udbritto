import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import get_args

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import ColumnElement, and_, func, null, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user, trading_org
from app.idempotency import idempotency_key, remember, replay
from app.models import AuditLog, EventAnnouncement, EventInterest, Listing, Need, Order, Org, User
from app.pagination import Page, PageParams, offset_of, offset_page, page_params
from app.ratelimit import Throttle
from app.schemas.listings import (
    MAX_PHOTO_BYTES,
    BrowseOut,
    ListingIn,
    ListingOut,
    ListingState,
    MineOut,
    PhotoContentType,
    PhotoIn,
    PhotoUploadOut,
    SafetyRuleOut,
    WithdrawIn,
)
from app.services.effects import after_commit
from app.services.needs import sync_need
from app.services.notify import alert_needs, enqueue, notify, send_queued
from app.services.orders import Actor, transition
from app.services.relief import scale, zones_at
from app.services.safety_rules import (
    BASE,
    STORAGE_FOR_KIND,
    SafetyError,
    deadline_cap,
    load_hours,
)
from app.services.storage import confirm, photo_url, presign_photo_upload
from app.services.transport import blur, estimates, load_rates, near, road_km_sql

router = APIRouter(prefix="/listings", tags=["listings"])

PHOTO_THROTTLE = Throttle(limit=30, seconds=3600)  # presigned photo uploads per org
# Orders still in play: a listing with any of these can't change unit/kind/storage.
LIVE = ("requested", "accepted", "transport_agreed", "ready_for_pickup", "picked_up", "disputed")
WAITING = ("accepted", "transport_agreed", "ready_for_pickup")  # withdraw needs force
LOCKED_FIELDS = ("unit", "kind", "storage")


async def restaurant_org(org: Org = Depends(trading_org)) -> Org:
    if org.type != "restaurant":
        raise HTTPException(403, "restaurant_only")
    return org


def _state(listing: Listing, now: datetime) -> ListingState:
    if listing.status != "active":
        return listing.status  # type: ignore[return-value]
    if listing.deadline <= now:
        return "expired"
    # Computed, not stored: cancelling an order gives portions back without a status flip.
    return "fully_claimed" if listing.qty_remaining <= 0 else "active"


def feeds(listing: Listing, kg_per_person: float) -> int | None:
    if listing.unit == "portion":
        return int(listing.qty_remaining)
    if listing.kind == "cooked_meal" and listing.unit == "kg":
        return int(listing.qty_remaining / Decimal(str(kg_per_person)))
    return None


def _out(listing: Listing, now: datetime) -> ListingOut:
    return ListingOut.model_validate(
        {
            **{c: getattr(listing, c) for c in ListingOut.model_fields if hasattr(listing, c)},
            "photo_urls": [photo_url(k) for k in listing.photos],
            "state": _state(listing, now),
            "feeds": feeds(listing, get_settings().kg_per_person),
        }
    )


async def _check(
    db: AsyncSession, org: Org, body: ListingIn, posted_at: datetime, now: datetime
) -> None:
    if body.pickup_from >= body.deadline:
        raise HTTPException(422, "pickup_after_deadline")
    if body.deadline <= now:
        raise HTTPException(422, "deadline_past")
    try:
        cap = deadline_cap(
            await load_hours(db),
            body.kind,
            body.storage,
            body.cooked_at,
            body.expiry_date,
            posted_at,
        )
    except SafetyError as e:
        raise HTTPException(422, e.code) from e
    if body.deadline > cap:
        raise HTTPException(422, "deadline_past_cap")
    prefix = f"listings/{org.id}/"
    if any(not k.startswith(prefix) or ".." in k for k in body.photos):
        raise HTTPException(422, "invalid_photo")


async def _confirm_photos(keys: list[str], known: list[str]) -> None:
    """New photo keys must really be uploaded, small, and an image (else 400 upload_invalid)."""
    bucket, types = get_settings().r2_photos_bucket, set(get_args(PhotoContentType))
    for k in keys:
        if k not in known:
            await confirm(bucket, k, MAX_PHOTO_BYTES, types)


def _fields(body: ListingIn) -> dict[str, object]:
    return body.model_dump(exclude={"hygiene_ok", "ai_parse_id", "need_id", "event_id"})


@router.get("/rules")
async def rules(
    _: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[SafetyRuleOut]:
    hours = await load_hours(db)
    return [
        SafetyRuleOut(
            storage=s,
            max_hours=h,
            base=BASE[s],
            kinds=[k for k, ss in STORAGE_FOR_KIND.items() if s in ss],
        )
        for s, h in hours.items()
    ]


@router.post("/photos", status_code=201)
async def add_photo(body: PhotoIn, org: Org = Depends(restaurant_org)) -> PhotoUploadOut:
    if retry_after := PHOTO_THROTTLE.hit(str(org.id)):
        raise HTTPException(429, "too_many_requests", headers={"Retry-After": str(retry_after)})
    ext = "webp" if body.content_type == "image/webp" else "jpg"
    key = f"listings/{org.id}/{uuid.uuid4()}.{ext}"
    return PhotoUploadOut(
        key=key,
        url=photo_url(key),
        upload_url=presign_photo_upload(key, body.content_type, body.size),
    )


async def _offer_for_need(db: AsyncSession, need_id: uuid.UUID, listing: Listing, org: Org) -> None:
    """A restaurant answered a need from "needs near me": tell that need's org directly."""
    need = await db.get(Need, need_id)
    if need is not None and need.status == "open" and need.org_id != org.id:
        payload = {"org": org.name_bn, "title": listing.title_bn}
        await notify(db, [need.org_id], "need_match", payload)


@router.post("", status_code=201, response_model=ListingOut)
async def create_listing(
    body: ListingIn,
    org: Org = Depends(restaurant_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
    key: str | None = Depends(idempotency_key),
) -> ListingOut | JSONResponse:
    if (stored := await replay(db, user.id, key)) is not None:
        return stored
    now = datetime.now(UTC)
    await _check(db, org, body, now, now)
    if body.ai_parse_id is not None:  # must be this org's own parse, or the edit-rate lies
        log = await db.get(AuditLog, body.ai_parse_id)
        if log is None or (log.action, log.entity_id) != ("ai.parse_listing", str(org.id)):
            raise HTTPException(422, "invalid_ai_parse")
        if await db.scalar(select(Listing.id).where(Listing.ai_parse_id == body.ai_parse_id)):
            raise HTTPException(409, "ai_parse_used")
    event = None
    if body.event_id is not None:  # locked, so an event is posted at most once
        event = await db.get(EventAnnouncement, body.event_id, with_for_update=True)
        if event is None or event.org_id != org.id or event.status != "announced":
            raise HTTPException(409, "event_closed")
    await _confirm_photos(body.photos, [])
    listing = Listing(
        org_id=org.id, qty_remaining=body.quantity, ai_parse_id=body.ai_parse_id, **_fields(body)
    )
    db.add(listing)
    await db.flush()
    await db.refresh(listing)
    if event is not None:
        event.status, event.listing_id = "posted", listing.id
        q = select(EventInterest.org_id).where(EventInterest.event_id == event.id)
        interested = list((await db.scalars(q)).all())
        payload = {"org": org.name_bn, "title": listing.title_bn}
        await enqueue(db, interested, "event_posted", payload)  # committed with the listing
    out = _out(listing, now)
    remember(db, user.id, key, 201, out)
    await db.commit()
    await send_queued(db)  # interested orgs hear before the general need alerts
    await after_commit(alert_needs(db, listing, org))
    if body.need_id is not None:
        await after_commit(_offer_for_need(db, body.need_id, listing, org))
    return out


@router.get("/mine")
async def my_listings(
    org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> list[MineOut]:
    q = (
        select(Listing)
        .where(Listing.org_id == org.id)
        .order_by(Listing.created_at.desc())
        .limit(200)
    )
    now = datetime.now(UTC)
    outs = [_out(x, now) for x in (await db.scalars(q)).all()]
    active = [o.id for o in outs if o.state == "active"]
    requests: dict[uuid.UUID, int] = {}
    needs: dict[tuple[str, str], int] = {}
    if active:
        rq = (
            select(Order.listing_id, func.count())
            .where(Order.listing_id.in_(active), Order.status == "requested")
            .group_by(Order.listing_id)
        )
        requests = {lid: n for lid, n in (await db.execute(rq)).all()}
        # Same filters as alert_needs (services/notify.py), counted once per kind and unit.
        nq = (
            select(Need.category, Need.unit, func.count())
            .join(Org, Org.id == Need.org_id)
            .where(
                Need.status == "open",
                Need.window_end > now,
                Need.org_id != org.id,
                Org.verification_status == "approved",
                near(org.lat, org.lng, get_settings().match_radius_km),
            )
            .group_by(Need.category, Need.unit)
        )
        needs = {(k, u): n for k, u, n in (await db.execute(nq)).all()}
    return [
        MineOut(
            **o.model_dump(),
            open_requests=requests.get(o.id, 0) if o.state == "active" else 0,
            nearby_needs=needs.get((o.kind, o.unit), 0) if o.state == "active" else 0,
        )
        for o in outs
    ]


async def _own_active(db: AsyncSession, org: Org, listing_id: uuid.UUID) -> Listing:
    listing = await db.get(Listing, listing_id, with_for_update=True)
    if listing is None or listing.org_id != org.id:
        raise HTTPException(404, "not_found")
    if _state(listing, datetime.now(UTC)) != "active":
        raise HTTPException(409, "not_editable")
    return listing


@router.put("/{listing_id}")
async def edit_listing(
    listing_id: uuid.UUID,
    body: ListingIn,
    org: Org = Depends(restaurant_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> ListingOut:
    listing = await _own_active(db, org, listing_id)
    now = datetime.now(UTC)
    await _check(db, org, body, listing.created_at, now)
    new = _fields(body)
    changed = sorted(k for k, v in new.items() if getattr(listing, k) != v)
    if any(f in changed for f in LOCKED_FIELDS):
        live = select(Order.id).where(Order.listing_id == listing.id, Order.status.in_(LIVE))
        if await db.scalar(live.limit(1)) is not None:
            raise HTTPException(409, "listing_locked_fields")
    # Keep whatever is already claimed claimed: remaining moves by the same amount as quantity.
    remaining = listing.qty_remaining + body.quantity - listing.quantity
    if remaining < 0:
        raise HTTPException(409, "quantity_below_claimed")
    await _confirm_photos(body.photos, listing.photos)
    for k, v in new.items():
        setattr(listing, k, v)
    listing.qty_remaining = remaining
    if changed:
        detail = {"fields": changed}
        db.add(
            AuditLog(
                actor_id=user.id, action="listing.edit", entity_id=str(listing.id), detail=detail
            )
        )
    await db.commit()
    return _out(listing, now)


async def close_listing(
    db: AsyncSession,
    listing: Listing,
    statuses: tuple[str, ...],
    reason: str,
    actor: Actor,
    user_id: uuid.UUID,
    by_org: uuid.UUID | None,
) -> list[Order]:
    """Withdraw `listing` and cancel its orders in `statuses` (the caller holds the listing lock
    and commits). Used by the owner's withdraw and an admin takedown."""
    orders = list(
        (
            await db.scalars(
                select(Order)
                .where(Order.listing_id == listing.id, Order.status.in_(statuses))
                .order_by(Order.id)
                .with_for_update()
            )
        ).all()
    )
    for o in orders:  # the listing is withdrawn, so its qty_remaining needn't get them back
        o.cancel_reason = reason
        o.cancelled_by = by_org
        await transition(db, o, "cancelled", actor, user_id, {"reason": reason})
    listing.status = "withdrawn"
    for need_id in {o.need_id for o in orders}:
        await sync_need(db, need_id)
    return orders


@router.post("/{listing_id}/withdraw")
async def withdraw_listing(
    listing_id: uuid.UUID,
    body: WithdrawIn | None = None,
    org: Org = Depends(restaurant_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> ListingOut:
    """Requested orders are cancelled; orders already accepted need `force` (409 otherwise)."""
    body = body or WithdrawIn()
    listing = await _own_active(db, org, listing_id)
    statuses = ("requested", *WAITING) if body.force else ("requested",)
    if not body.force:
        waiting = select(Order.id).where(Order.listing_id == listing.id, Order.status.in_(WAITING))
        if await db.scalar(waiting.limit(1)) is not None:
            raise HTTPException(409, "listing_has_active_orders")
    reason = body.reason or "listing_withdrawn"
    orders = await close_listing(db, listing, statuses, reason, "donor", user.id, org.id)
    detail = {"force": body.force, "cancelled": [str(o.id) for o in orders]}
    db.add(
        AuditLog(
            actor_id=user.id, action="listing.withdraw", entity_id=str(listing.id), detail=detail
        )
    )
    await db.commit()
    await send_queued(db)
    return _out(listing, datetime.now(UTC))


@router.get("")
async def browse(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
    page: PageParams = Depends(page_params),
) -> Page[BrowseOut]:
    """Open offers, nearest first (then soonest deadline). Viewers without an approved org see
    them too (demo mode), but only inside the pilot zone; they can't order."""
    now = datetime.now(UTC)
    s = get_settings()
    viewer = await db.get(Org, user.org_id) if user.org_id else None
    km: ColumnElement[float | None] = (
        road_km_sql(viewer.lat, viewer.lng) if viewer else null()  # type: ignore[assignment]
    )
    q = (
        select(Listing, Org, km)
        .join(Org, Org.id == Listing.org_id)
        .where(
            Listing.status == "active",
            Listing.deadline > now,
            Listing.qty_remaining > 0,
            Org.verification_status == "approved",
        )
    )
    if viewer is None or viewer.verification_status != "approved":
        lat0, lng0, lat1, lng1 = s.pilot_bbox
        q = q.where(and_(Org.lat.between(lat0, lat1), Org.lng.between(lng0, lng1)))
    if viewer is not None:
        # Inside a relief zone: search twice as far, and dry goods (they keep) first.
        relief = bool(await zones_at(db, viewer.lat, viewer.lng, now))
        radius = scale(s.browse_radius_km, relief)
        q = q.where(
            Listing.org_id != viewer.id,
            near(viewer.lat, viewer.lng, radius),
            km <= radius,
        )
        if viewer.type == "restaurant":
            q = q.where(Listing.kind == "ingredient")  # cooked meals go to NGOs/kitchens only
        if relief:
            q = q.order_by(Listing.kind != "ingredient")
        q = q.order_by(km)
    q = q.order_by(Listing.deadline, Listing.id)
    offset = offset_of(page)
    rows = (await db.execute(q.offset(offset).limit(page.limit + 1))).all()
    rates = await load_rates(db)
    out = []
    for listing, org, d in rows:
        out.append(
            BrowseOut(
                **_out(listing, now).model_dump(),
                org_name_bn=org.name_bn,
                org_type=org.type,
                zone=org.zone,
                org_trust_score=org.trust_score,
                org_ratings_count=org.ratings_count,
                lat=blur(org.lat),
                lng=blur(org.lng),
                distance_km=None if d is None else round(d, 1),
                transport=[] if d is None else estimates(rates, d),
            )
        )
    return offset_page(out, page, offset)
