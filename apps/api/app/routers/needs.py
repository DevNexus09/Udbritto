import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user, trading_org
from app.idempotency import idempotency_key, remember, replay
from app.models import AuditLog, Listing, Need, Order, Org, User
from app.pagination import Page, PageParams, offset_of, offset_page, page_params, paginate
from app.qty import check_qty
from app.routers.listings import LIVE, restaurant_org
from app.schemas.needs import NearNeedOut, NeedIn, NeedOut, NeedPatch, NeedState
from app.services.matching import Match, match
from app.services.needs import covered, to_offer, to_spec
from app.services.transport import load_rates, near, road_km_sql

router = APIRouter(prefix="/needs", tags=["needs"])


def _state(need: Need, now: datetime) -> NeedState:
    if need.status != "open":
        return need.status  # type: ignore[return-value]
    return "expired" if need.window_end <= now else "open"


def _out(need: Need, now: datetime, qty_covered: Decimal) -> NeedOut:
    return NeedOut.model_validate(
        {
            **{c: getattr(need, c) for c in NeedOut.model_fields if hasattr(need, c)},
            "state": _state(need, now),
            "qty_covered": qty_covered,
        }
    )


async def _outs(db: AsyncSession, needs: list[Need], now: datetime) -> list[NeedOut]:
    got = await covered(db, (n.id for n in needs))
    return [_out(n, now, got[n.id]) for n in needs]


def _check_window(start: datetime, end: datetime, now: datetime, repeat: bool) -> None:
    if start >= end:
        raise HTTPException(422, "window_invalid")
    if end <= now:
        raise HTTPException(422, "window_past")
    if repeat and end - start > timedelta(days=1):
        raise HTTPException(422, "window_too_long")  # a daily window can't overlap the next


@router.post("", status_code=201, response_model=NeedOut)
async def create_need(
    body: NeedIn,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
    key: str | None = Depends(idempotency_key),
) -> NeedOut | JSONResponse:
    if (stored := await replay(db, user.id, key)) is not None:
        return stored
    now = datetime.now(UTC)
    _check_window(body.window_start, body.window_end, now, body.repeat_daily)
    if org.type == "restaurant" and body.category != "ingredient":
        raise HTTPException(422, "restaurant_ingredients_only")  # cooked meals go to NGOs only
    need = Need(org_id=org.id, **body.model_dump())
    db.add(need)
    await db.flush()
    await db.refresh(need)
    out = _out(need, now, Decimal(0))
    remember(db, user.id, key, 201, out)
    await db.commit()
    return out


@router.get("/mine")
async def my_needs(
    org: Org = Depends(trading_org),
    db: AsyncSession = Depends(get_session),
    page: PageParams = Depends(page_params),
) -> Page[NeedOut]:
    got = await paginate(db, select(Need).where(Need.org_id == org.id), Need, page)
    return Page(items=await _outs(db, got.items, datetime.now(UTC)), next_cursor=got.next_cursor)


async def _own(db: AsyncSession, org: Org, need_id: uuid.UUID) -> Need:
    need = await db.get(Need, need_id, with_for_update=True)
    if need is None or need.org_id != org.id:
        raise HTTPException(404, "not_found")
    return need


@router.patch("/{need_id}")
async def edit_need(
    need_id: uuid.UUID,
    body: NeedPatch,
    org: Org = Depends(trading_org),
    db: AsyncSession = Depends(get_session),
) -> NeedOut:
    need = await _own(db, org, need_id)
    now = datetime.now(UTC)
    if _state(need, now) != "open":
        raise HTTPException(409, "need_not_open")
    check_qty(need.unit, body.quantity)
    _check_window(body.window_start, body.window_end, now, body.repeat_daily)
    got = (await covered(db, [need.id]))[need.id]
    if body.quantity < got:
        raise HTTPException(409, "quantity_below_covered")
    for k, v in body.model_dump().items():
        setattr(need, k, v)
    if got >= need.quantity:
        need.status = "fulfilled"
    await db.commit()
    return _out(need, now, got)


async def _set_status(
    db: AsyncSession, need: Need, user: User, status: str, now: datetime
) -> NeedOut:
    need.status = status
    db.add(AuditLog(actor_id=user.id, action=f"need.{status}", entity_id=str(need.id)))
    await db.commit()
    return (await _outs(db, [need], now))[0]


@router.post("/{need_id}/close")
async def close_need(
    need_id: uuid.UUID,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> NeedOut:
    need = await _own(db, org, need_id)
    if need.status != "open":
        raise HTTPException(409, "need_not_open")
    return await _set_status(db, need, user, "closed", datetime.now(UTC))


@router.post("/{need_id}/reopen")
async def reopen_need(
    need_id: uuid.UUID,
    org: Org = Depends(trading_org),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> NeedOut:
    need = await _own(db, org, need_id)
    now = datetime.now(UTC)
    if need.status != "closed" or need.window_end <= now:
        raise HTTPException(409, "need_not_reopenable")
    return await _set_status(db, need, user, "open", now)


@router.get("/near")
async def needs_near(
    org: Org = Depends(restaurant_org),
    db: AsyncSession = Depends(get_session),
    page: PageParams = Depends(page_params),
) -> Page[NearNeedOut]:
    """Open needs from other verified orgs near this restaurant, nearest first."""
    now = datetime.now(UTC)
    radius = get_settings().browse_radius_km
    km = road_km_sql(org.lat, org.lng)
    q = (
        select(Need, Org, km)
        .join(Org, Org.id == Need.org_id)
        .where(
            Need.status == "open",
            Need.window_end > now,
            Need.org_id != org.id,
            Org.verification_status == "approved",
            near(org.lat, org.lng, radius),
            km <= radius,
        )
        .order_by(km, Need.window_end, Need.id)
    )
    offset = offset_of(page)
    rows = (await db.execute(q.offset(offset).limit(page.limit + 1))).all()
    outs = await _outs(db, [n for n, _, _ in rows], now)
    items = [
        NearNeedOut(
            **out.model_dump(),
            org_name_bn=other.name_bn,
            org_type=other.type,
            zone=other.zone,
            distance_km=round(d, 1),
        )
        for out, (_, other, d) in zip(outs, rows, strict=True)
    ]
    return offset_page(items, page, offset)


@router.get("/{need_id}/matches")
async def need_matches(
    need_id: uuid.UUID, org: Org = Depends(trading_org), db: AsyncSession = Depends(get_session)
) -> list[Match]:
    """Suggested offers for one of the caller's open needs: singles, else two-restaurant pairs,
    else partial singles. Listings the org already has a live order on are left out."""
    need = await db.get(Need, need_id)
    if need is None or need.org_id != org.id:
        raise HTTPException(404, "not_found")
    now = datetime.now(UTC)
    if _state(need, now) != "open":
        return []
    ordered = select(Order.listing_id).where(
        Order.recipient_org_id == org.id, Order.status.in_(LIVE)
    )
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
            Listing.id.not_in(ordered),
            Listing.pickup_from <= need.window_end,
            Org.verification_status == "approved",
            near(org.lat, org.lng, get_settings().match_radius_km),
        )
        .limit(500)
    )
    offers = [to_offer(li, o) for li, o in (await db.execute(q)).all()]
    return match(to_spec(need, org), offers, await load_rates(db), now)
