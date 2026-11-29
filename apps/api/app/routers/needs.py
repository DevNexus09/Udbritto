import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import trading_org
from app.models import Listing, Need, Org
from app.routers.listings import BROWSE_RADIUS_KM, restaurant_org
from app.schemas.needs import NearNeedOut, NeedIn, NeedOut, NeedState
from app.services.matching import RADIUS_KM, Match, NeedSpec, Offer, match
from app.services.transport import load_rates, near, road_km

router = APIRouter(prefix="/needs", tags=["needs"])


def _state(need: Need, now: datetime) -> NeedState:
    if need.status != "open":
        return "closed"
    return "expired" if need.window_end <= now else "open"


def _out(need: Need, now: datetime) -> NeedOut:
    return NeedOut.model_validate(
        {
            **{c: getattr(need, c) for c in NeedOut.model_fields if hasattr(need, c)},
            "state": _state(need, now),
        }
    )


@router.post("", status_code=201)
async def create_need(
    body: NeedIn, org: Org = Depends(trading_org), db: AsyncSession = Depends(get_session)
) -> NeedOut:
    now = datetime.now(UTC)
    if body.window_start >= body.window_end:
        raise HTTPException(422, "window_invalid")
    if body.window_end <= now:
        raise HTTPException(422, "window_past")
    if org.type == "restaurant" and body.category != "ingredient":
        raise HTTPException(422, "restaurant_ingredients_only")  # cooked meals go to NGOs only
    need = Need(org_id=org.id, **body.model_dump())
    db.add(need)
    await db.commit()
    await db.refresh(need)
    return _out(need, now)


@router.get("/mine")
async def my_needs(
    org: Org = Depends(trading_org), db: AsyncSession = Depends(get_session)
) -> list[NeedOut]:
    q = select(Need).where(Need.org_id == org.id).order_by(Need.created_at.desc()).limit(200)
    now = datetime.now(UTC)
    return [_out(x, now) for x in (await db.scalars(q)).all()]


@router.post("/{need_id}/close")
async def close_need(
    need_id: uuid.UUID, org: Org = Depends(trading_org), db: AsyncSession = Depends(get_session)
) -> NeedOut:
    need = await db.get(Need, need_id, with_for_update=True)
    if need is None or need.org_id != org.id:
        raise HTTPException(404, "not_found")
    need.status = "closed"
    await db.commit()
    return _out(need, datetime.now(UTC))


@router.get("/near")
async def needs_near(
    org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> list[NearNeedOut]:
    """Open needs from other verified orgs near this restaurant, nearest first."""
    now = datetime.now(UTC)
    q = (
        select(Need, Org)
        .join(Org, Org.id == Need.org_id)
        .where(
            Need.status == "open",
            Need.window_end > now,
            Need.org_id != org.id,
            Org.verification_status == "approved",
            near(org.lat, org.lng, BROWSE_RADIUS_KM),
        )
        .limit(500)
    )
    out = []
    for need, other in (await db.execute(q)).all():
        km = road_km(org.lat, org.lng, other.lat, other.lng)
        if km <= BROWSE_RADIUS_KM:
            out.append(
                NearNeedOut(
                    **_out(need, now).model_dump(),
                    org_name_bn=other.name_bn,
                    org_type=other.type,
                    zone=other.zone,
                    distance_km=round(km, 1),
                )
            )
    out.sort(key=lambda x: x.distance_km)
    return out[:100]


@router.get("/{need_id}/matches")
async def need_matches(
    need_id: uuid.UUID, org: Org = Depends(trading_org), db: AsyncSession = Depends(get_session)
) -> list[Match]:
    """Suggested offers for one of the caller's open needs: singles, else two-restaurant pairs."""
    need = await db.get(Need, need_id)
    if need is None or need.org_id != org.id:
        raise HTTPException(404, "not_found")
    now = datetime.now(UTC)
    if _state(need, now) != "open":
        return []
    q = (
        select(Listing, Org)
        .join(Org, Org.id == Listing.org_id)
        .where(
            Listing.status == "active",
            Listing.deadline > now,
            Listing.qty_remaining > 0,
            Listing.kind == need.category,  # restaurants can only post ingredient needs
            Listing.unit == need.unit,
            Listing.org_id != org.id,
            Org.verification_status == "approved",
            near(org.lat, org.lng, RADIUS_KM),
        )
        .limit(500)
    )
    offers = [
        Offer(
            listing_id=li.id,
            title_bn=li.title_bn,
            org_name_bn=o.name_bn,
            lat=o.lat,
            lng=o.lng,
            qty=li.qty_remaining,
            unit_price=li.price_per_unit,
            deadline=li.deadline,
        )
        for li, o in (await db.execute(q)).all()
    ]
    spec = NeedSpec(
        quantity=need.quantity,
        budget=need.max_budget_total,
        window_end=need.window_end,
        modes=need.transport_modes,
        lat=org.lat,
        lng=org.lng,
    )
    return match(spec, offers, await load_rates(db), now)
