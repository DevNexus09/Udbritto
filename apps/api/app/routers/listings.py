import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import current_user, trading_org
from app.models import AuditLog, Listing, Org, User
from app.schemas.listings import (
    BrowseOut,
    ListingIn,
    ListingOut,
    ListingState,
    PhotoIn,
    PhotoUploadOut,
    SafetyRuleOut,
)
from app.services.effects import after_commit
from app.services.notify import alert_needs
from app.services.safety_rules import (
    BASE,
    STORAGE_FOR_KIND,
    SafetyError,
    deadline_cap,
    load_hours,
)
from app.services.storage import photo_url, presign_photo_upload
from app.services.transport import blur, estimates, load_rates, near, road_km

router = APIRouter(prefix="/listings", tags=["listings"])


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


def _out(listing: Listing, now: datetime) -> ListingOut:
    return ListingOut.model_validate(
        {
            **{c: getattr(listing, c) for c in ListingOut.model_fields if hasattr(listing, c)},
            "photo_urls": [photo_url(k) for k in listing.photos],
            "state": _state(listing, now),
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


def _fields(body: ListingIn) -> dict[str, object]:
    return body.model_dump(exclude={"hygiene_ok", "ai_parse_id"})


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
    ext = "webp" if body.content_type == "image/webp" else "jpg"
    key = f"listings/{org.id}/{uuid.uuid4()}.{ext}"
    return PhotoUploadOut(
        key=key, url=photo_url(key), upload_url=presign_photo_upload(key, body.content_type)
    )


@router.post("", status_code=201)
async def create_listing(
    body: ListingIn, org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> ListingOut:
    now = datetime.now(UTC)
    await _check(db, org, body, now, now)
    if body.ai_parse_id is not None:  # must be this org's own parse, or the edit-rate lies
        log = await db.get(AuditLog, body.ai_parse_id)
        if log is None or (log.action, log.entity_id) != ("ai.parse_listing", str(org.id)):
            raise HTTPException(422, "invalid_ai_parse")
    listing = Listing(
        org_id=org.id, qty_remaining=body.quantity, ai_parse_id=body.ai_parse_id, **_fields(body)
    )
    db.add(listing)
    await db.commit()
    await db.refresh(listing)
    await after_commit(alert_needs(db, listing, org))
    return _out(listing, now)


@router.get("/mine")
async def my_listings(
    org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> list[ListingOut]:
    q = (
        select(Listing)
        .where(Listing.org_id == org.id)
        .order_by(Listing.created_at.desc())
        .limit(200)
    )
    now = datetime.now(UTC)
    return [_out(x, now) for x in (await db.scalars(q)).all()]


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
    db: AsyncSession = Depends(get_session),
) -> ListingOut:
    listing = await _own_active(db, org, listing_id)
    now = datetime.now(UTC)
    await _check(db, org, body, listing.created_at, now)
    # Keep whatever is already claimed claimed: remaining moves by the same amount as quantity.
    remaining = listing.qty_remaining + body.quantity - listing.quantity
    if remaining < 0:
        raise HTTPException(409, "quantity_below_claimed")
    for k, v in _fields(body).items():
        setattr(listing, k, v)
    listing.qty_remaining = remaining
    await db.commit()
    return _out(listing, now)


@router.post("/{listing_id}/withdraw")
async def withdraw_listing(
    listing_id: uuid.UUID,
    org: Org = Depends(restaurant_org),
    db: AsyncSession = Depends(get_session),
) -> ListingOut:
    listing = await _own_active(db, org, listing_id)
    listing.status = "withdrawn"
    await db.commit()
    return _out(listing, datetime.now(UTC))


BROWSE_RADIUS_KM = 15


@router.get("")
async def browse(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[BrowseOut]:
    """Open offers, nearest first. Unverified users see them too (demo mode); they can't order."""
    now = datetime.now(UTC)
    q = (
        select(Listing, Org)
        .join(Org, Org.id == Listing.org_id)
        .where(
            Listing.status == "active",
            Listing.deadline > now,
            Listing.qty_remaining > 0,
            Org.verification_status == "approved",
        )
        .order_by(Listing.deadline)
        .limit(500)  # shortcut: sorted by distance in Python; fine at one-zone pilot volume
    )
    viewer = await db.get(Org, user.org_id) if user.org_id else None
    if viewer is not None:
        q = q.where(near(viewer.lat, viewer.lng, BROWSE_RADIUS_KM))
        if viewer.type == "restaurant":
            q = q.where(Listing.kind == "ingredient")  # cooked meals go to NGOs/kitchens only
    rates = await load_rates(db)
    out = []
    for listing, org in (await db.execute(q)).all():
        km = road_km(viewer.lat, viewer.lng, org.lat, org.lng) if viewer else None
        if km is not None and km > BROWSE_RADIUS_KM:
            continue
        out.append(
            BrowseOut(
                **_out(listing, now).model_dump(),
                org_name_bn=org.name_bn,
                org_type=org.type,
                zone=org.zone,
                lat=blur(org.lat),
                lng=blur(org.lng),
                distance_km=None if km is None else round(km, 1),
                transport=[] if km is None else estimates(rates, km),
            )
        )
    if viewer is not None:
        out.sort(key=lambda x: x.distance_km or 0)
    return out[:100]
