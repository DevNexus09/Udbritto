"""Distance, travel-time and fare estimates between orgs, plus the public (blurred) location."""

import math
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Org, TransportRate

Mode = Literal["rickshaw", "cng", "bike", "van"]

# Starting values (taka, km/h). Seeded by the migration; admins edit the table later.
DEFAULT_RATES: dict[str, tuple[int, int, int]] = {
    "rickshaw": (30, 20, 8),
    "cng": (40, 25, 15),
    "bike": (30, 15, 18),
    "van": (80, 35, 12),
}
# shortcut: straight-line km x a Dhaka detour factor instead of a routing API.
# Phase 6 swaps in OpenRouteService travel times for matching.
ROAD_FACTOR = 1.4
BLUR_DEG = 0.003  # ~300 m grid; exact pins are revealed only after an order is accepted
KM_PER_DEG_LAT = 111.32


class Estimate(BaseModel):
    mode: Mode
    minutes: int
    cost: int  # taka, round trip


async def load_rates(db: AsyncSession) -> dict[str, tuple[int, int, int]]:
    rows = await db.scalars(select(TransportRate))
    return {**DEFAULT_RATES, **{r.mode: (r.base, r.per_km, r.kmh) for r in rows}}


def road_km(a_lat: float, a_lng: float, b_lat: float, b_lng: float) -> float:
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h)) * ROAD_FACTOR


def estimates(rates: dict[str, tuple[int, int, int]], km: float) -> list[Estimate]:
    """One-way travel minutes; cost = base + per_km x km x 2 (PLAN §5: the rider comes back)."""
    return [
        Estimate(
            mode=mode,
            minutes=max(1, round(km / kmh * 60)),
            cost=round(base + per_km * km * 2),
        )
        for mode, (base, per_km, kmh) in rates.items()
    ]


def blur(v: float) -> float:
    return round(round(v / BLUR_DEG) * BLUR_DEG, 6)


def near(lat: float, lng: float, km: float) -> ColumnElement[bool]:
    """Bounding-box prefilter on Org.lat/lng; callers refine with road_km."""
    dlat = km / KM_PER_DEG_LAT
    dlng = km / (KM_PER_DEG_LAT * math.cos(math.radians(lat)))
    return and_(Org.lat.between(lat - dlat, lat + dlat), Org.lng.between(lng - dlng, lng + dlng))


def road_km_sql(lat: float, lng: float) -> ColumnElement[float]:
    """road_km from (lat, lng) to Org.lat/lng, computed in Postgres so it can be sorted on."""
    p1, p2 = math.radians(lat), func.radians(Org.lat)
    dp, dl = (p2 - p1) / 2, (func.radians(Org.lng) - math.radians(lng)) / 2
    h = func.power(func.sin(dp), 2) + math.cos(p1) * func.cos(p2) * func.power(func.sin(dl), 2)
    return 2 * 6371 * ROAD_FACTOR * func.asin(func.sqrt(func.least(h, 1.0)))
