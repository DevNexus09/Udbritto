"""Relief zones: circles an admin draws around a disaster area. Inside one, search and need
alerts reach RELIEF_RADIUS_FACTOR times as far, once however many zones overlap."""

import math
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ReliefZone

RELIEF_RADIUS_FACTOR = 2


def km_between(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> float:
    """Straight-line km. Not transport.road_km: a drawn circle has no road detour."""
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


async def active_zones(db: AsyncSession, now: datetime) -> Sequence[ReliefZone]:
    q = select(ReliefZone).where(ReliefZone.active, ReliefZone.ends_at > now)
    return (await db.scalars(q.order_by(ReliefZone.created_at))).all()


def covering(zones: Sequence[ReliefZone], lat: float, lng: float) -> list[ReliefZone]:
    return [z for z in zones if km_between(z.lat, z.lng, lat, lng) <= z.radius_km]


async def zones_at(db: AsyncSession, lat: float, lng: float, now: datetime) -> list[ReliefZone]:
    # shortcut: in-Python filter, fine below ~100 active zones; move to SQL if it grows.
    return covering(await active_zones(db, now), lat, lng)


def scale(radius: float, in_zone: bool) -> float:
    return radius * RELIEF_RADIUS_FACTOR if in_zone else radius
