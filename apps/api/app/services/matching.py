"""Need -> offers matcher (PLAN §5): single listings first, then two-restaurant split pickups.

Pure functions over plain values so the rules are unit-testable without a database.
shortcut: travel uses road_km (haversine x detour factor), not OpenRouteService. Swap in an ORS
matrix call here if pilot data shows the estimates are off.
"""

import itertools
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.services.transport import road_km

TOP_CANDIDATES = 25
TOP_FOR_PAIRS = 15
PARTIAL_MIN = 7  # partial suggestions must cover at least 7/10 of the need


@dataclass(frozen=True)
class Offer:
    listing_id: uuid.UUID
    title_bn: str
    org_name_bn: str
    lat: float
    lng: float
    qty: Decimal  # remaining
    unit_price: int
    deadline: datetime
    pickup_from: datetime | None = None  # can't be collected before this


@dataclass(frozen=True)
class NeedSpec:
    quantity: Decimal
    budget: int  # whole taka; 0 = donations only
    window_end: datetime
    modes: list[str]
    lat: float
    lng: float
    radius_km: float = 5
    window_start: datetime | None = None


class MatchPart(BaseModel):
    listing_id: uuid.UUID
    title_bn: str
    org_name_bn: str
    qty: float
    unit_price: int
    deadline: datetime


class Match(BaseModel):
    kind: Literal["single", "pair", "partial"]
    parts: list[MatchPart]
    food_cost: int
    transport_mode: str
    transport_cost: int
    total_cost: int
    minutes: int  # travel time of the whole route: recipient -> stop(s) -> recipient
    total_qty: float
    coverage_pct: int


Window = tuple[datetime | None, datetime]  # (earliest, latest) arrival at a stop


def _window(need: NeedSpec, o: Offer) -> Window:
    """When this offer can be picked up for this need."""
    earliest = max((t for t in (o.pickup_from, need.window_start) if t), default=None)
    return earliest, min(o.deadline, need.window_end)


def _best_mode(
    need: NeedSpec,
    rates: dict[str, tuple[int, int, int]],
    legs: list[float],
    stops: list[Window],
    now: datetime,
) -> tuple[str, int, int] | None:
    """Cheapest allowed mode reaching every stop inside its window (waiting if early) and home
    by the end of the need's window. legs[-1] is the way home."""
    best: tuple[str, int, int] | None = None
    for mode in need.modes:
        if mode not in rates:
            continue
        base, per_km, kmh = rates[mode]
        at, ok = now, True
        for km, (earliest, latest) in zip(legs, [*stops, (None, need.window_end)], strict=True):
            at += timedelta(minutes=km / kmh * 60)
            if earliest is not None and at < earliest:
                at = earliest
            ok = ok and at <= latest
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


def _part(o: Offer, qty: Decimal) -> MatchPart:
    return MatchPart(
        listing_id=o.listing_id,
        title_bn=o.title_bn,
        org_name_bn=o.org_name_bn,
        qty=float(qty),
        unit_price=o.unit_price,
        deadline=o.deadline,
    )


def _match(
    need: NeedSpec,
    kind: Literal["single", "pair", "partial"],
    parts: list[tuple[Offer, Decimal]],
    mode: tuple[str, int, int],
) -> Match | None:
    """The match, or None if it's over budget."""
    food = round(sum(q * o.unit_price for o, q in parts))
    if not _fits_budget(need, food, mode[1]):
        return None
    total = sum(q for _, q in parts)
    return Match(
        kind=kind,
        parts=[_part(o, q) for o, q in parts],
        food_cost=food,
        transport_mode=mode[0],
        transport_cost=mode[1],
        total_cost=food + mode[1],
        minutes=mode[2],
        total_qty=float(total),
        coverage_pct=min(100, int(total * 100 / need.quantity)),
    )


def _cheapest(matches: list[Match]) -> list[Match]:
    return sorted(matches, key=lambda m: (m.total_cost, m.minutes))


def match(
    need: NeedSpec, offers: list[Offer], rates: dict[str, tuple[int, int, int]], now: datetime
) -> list[Match]:
    """Up to 5 single-listing matches; if none covers the quantity, up to 3 two-stop pairs; if
    there are none either, up to 3 single listings covering at least 70% (`partial`)."""
    home = (need.lat, need.lng)
    dist = {o.listing_id: road_km(*home, o.lat, o.lng) for o in offers}  # each pair once
    near = sorted(
        (o for o in offers if dist[o.listing_id] <= need.radius_km and o.deadline > now),
        key=lambda o: dist[o.listing_id],
    )[:TOP_CANDIDATES]

    def single(o: Offer, qty: Decimal, kind: Literal["single", "partial"]) -> Match | None:
        d = dist[o.listing_id]
        mode = _best_mode(need, rates, [d, d], [_window(need, o)], now)
        return _match(need, kind, [(o, qty)], mode) if mode else None

    singles = [
        m for o in near if o.qty >= need.quantity if (m := single(o, need.quantity, "single"))
    ]
    if singles:
        return _cheapest(singles)[:5]

    pairs: list[Match] = []
    for a, b in itertools.permutations(near[:TOP_FOR_PAIRS], 2):  # ordered: route home -> a -> b
        if a.qty + b.qty < need.quantity:
            continue
        legs = [dist[a.listing_id], road_km(a.lat, a.lng, b.lat, b.lng), dist[b.listing_id]]
        mode = _best_mode(need, rates, legs, [_window(need, a), _window(need, b)], now)
        if mode is None:
            continue
        cheap, dear = sorted((a, b), key=lambda o: o.unit_price)  # fill from the cheaper one first
        q_cheap = min(cheap.qty, need.quantity)
        q_dear = need.quantity - q_cheap
        if q_dear <= 0:
            continue  # one listing alone covers it; not a split
        qty = {cheap.listing_id: q_cheap, dear.listing_id: q_dear}
        if m := _match(need, "pair", [(a, qty[a.listing_id]), (b, qty[b.listing_id])], mode):
            pairs.append(m)
    # The same two listings in both orders: keep the better route only.
    best: dict[frozenset[uuid.UUID], Match] = {}
    for m in _cheapest(pairs):
        best.setdefault(frozenset(p.listing_id for p in m.parts), m)
    if best:
        return list(best.values())[:3]

    partial = [
        m
        for o in near
        if need.quantity * PARTIAL_MIN <= o.qty * 10 < need.quantity * 10
        if (m := single(o, o.qty, "partial"))
    ]
    return sorted(partial, key=lambda m: (-m.coverage_pct, m.total_cost))[:3]
