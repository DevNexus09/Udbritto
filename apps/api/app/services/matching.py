"""Need -> offers matcher (PLAN §5): single listings first, then two-restaurant split pickups.

Pure functions over plain values so the rules are unit-testable without a database.
shortcut: travel uses road_km (haversine x detour factor), not OpenRouteService. Swap in an ORS
matrix call here if pilot data shows the estimates are off.
"""

import itertools
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel

from app.services.transport import road_km

RADIUS_KM = 5
TOP_CANDIDATES = 25
TOP_FOR_PAIRS = 15


@dataclass(frozen=True)
class Offer:
    listing_id: uuid.UUID
    title_bn: str
    org_name_bn: str
    lat: float
    lng: float
    qty: float  # remaining
    unit_price: int
    deadline: datetime


@dataclass(frozen=True)
class NeedSpec:
    quantity: float
    budget: int  # whole taka; 0 = donations only
    window_end: datetime
    modes: list[str]
    lat: float
    lng: float


class MatchPart(BaseModel):
    listing_id: uuid.UUID
    title_bn: str
    org_name_bn: str
    qty: float
    unit_price: int
    deadline: datetime


class Match(BaseModel):
    parts: list[MatchPart]
    food_cost: int
    transport_mode: str
    transport_cost: int
    total_cost: int
    minutes: int  # whole route: recipient -> stop(s) -> recipient


def _best_mode(
    need: NeedSpec,
    rates: dict[str, tuple[int, int, int]],
    legs: list[float],
    deadlines: list[datetime],
    now: datetime,
) -> tuple[str, int, int] | None:
    """Cheapest allowed mode reaching every stop before its deadline. legs[-1] is the way home."""
    best: tuple[str, int, int] | None = None
    for mode in need.modes:
        if mode not in rates:
            continue
        base, per_km, kmh = rates[mode]
        t, ok = 0.0, True
        for km, deadline in zip(legs, deadlines, strict=True):
            t += km / kmh * 60
            ok = ok and now + timedelta(minutes=t) <= min(deadline, need.window_end)
        if not ok:
            continue
        cost = round(base + per_km * sum(legs))
        minutes = max(1, round(sum(legs) / kmh * 60))
        if best is None or (cost, minutes) < (best[1], best[2]):
            best = (mode, cost, minutes)
    return best


def _fits_budget(need: NeedSpec, food: int, transport: int) -> bool:
    # Budget 0 means "donations only": food must be free, the ride is paid off-platform anyway.
    return food == 0 if need.budget == 0 else food + transport <= need.budget


def _part(o: Offer, qty: float) -> MatchPart:
    return MatchPart(
        listing_id=o.listing_id,
        title_bn=o.title_bn,
        org_name_bn=o.org_name_bn,
        qty=qty,
        unit_price=o.unit_price,
        deadline=o.deadline,
    )


def match(
    need: NeedSpec, offers: list[Offer], rates: dict[str, tuple[int, int, int]], now: datetime
) -> list[Match]:
    """Up to 5 single-listing matches; if none covers the quantity, up to 3 two-stop pairs."""
    home = (need.lat, need.lng)

    def km(a: tuple[float, float], b: tuple[float, float]) -> float:
        return road_km(*a, *b)

    near = sorted(
        (o for o in offers if km(home, (o.lat, o.lng)) <= RADIUS_KM and o.deadline > now),
        key=lambda o: km(home, (o.lat, o.lng)),
    )[:TOP_CANDIDATES]

    singles: list[Match] = []
    for o in near:
        if o.qty < need.quantity:
            continue
        d = km(home, (o.lat, o.lng))
        mode = _best_mode(need, rates, [d, d], [o.deadline, need.window_end], now)
        if mode is None:
            continue
        food = round(need.quantity * o.unit_price)
        if _fits_budget(need, food, mode[1]):
            singles.append(
                Match(
                    parts=[_part(o, need.quantity)],
                    food_cost=food,
                    transport_mode=mode[0],
                    transport_cost=mode[1],
                    total_cost=food + mode[1],
                    minutes=mode[2],
                )
            )
    if singles:
        return sorted(singles, key=lambda m: (m.total_cost, m.minutes))[:5]

    pairs: list[Match] = []
    for a, b in itertools.permutations(near[:TOP_FOR_PAIRS], 2):  # ordered: route home -> a -> b
        if a.qty + b.qty < need.quantity:
            continue
        pa, pb = (a.lat, a.lng), (b.lat, b.lng)
        legs = [km(home, pa), km(pa, pb), km(pb, home)]
        mode = _best_mode(need, rates, legs, [a.deadline, b.deadline, need.window_end], now)
        if mode is None:
            continue
        cheap, dear = sorted((a, b), key=lambda o: o.unit_price)  # fill from the cheaper one first
        q_cheap = min(cheap.qty, need.quantity)
        q_dear = need.quantity - q_cheap
        if q_dear <= 0:
            continue  # one listing alone covers it; not a split
        food = round(q_cheap * cheap.unit_price + q_dear * dear.unit_price)
        if not _fits_budget(need, food, mode[1]):
            continue
        qty = {cheap.listing_id: q_cheap, dear.listing_id: q_dear}
        pairs.append(
            Match(
                parts=[_part(a, qty[a.listing_id]), _part(b, qty[b.listing_id])],
                food_cost=food,
                transport_mode=mode[0],
                transport_cost=mode[1],
                total_cost=food + mode[1],
                minutes=mode[2],
            )
        )
    # The same two listings in both orders: keep the better route only.
    best: dict[frozenset[uuid.UUID], Match] = {}
    for m in sorted(pairs, key=lambda m: (m.total_cost, m.minutes)):
        best.setdefault(frozenset(p.listing_id for p in m.parts), m)
    return list(best.values())[:3]
