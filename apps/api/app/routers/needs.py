import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import trading_org
from app.models import Need, Org
from app.routers.listings import BROWSE_RADIUS_KM, restaurant_org
from app.schemas.needs import NearNeedOut, NeedIn, NeedOut, NeedState
from app.services.transport import near, road_km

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
