"""Need fulfilment (PLAN M1): orders placed for a need count towards it once accepted."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Listing, Need, Order, Org
from app.services.matching import NeedSpec, Offer

# Orders that no longer count towards their need.
DROPPED = ("declined", "cancelled", "expired", "no_show")  # food that never reached the need


async def covered(db: AsyncSession, need_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """Accepted quantity of each need's live orders."""
    ids = list(need_ids)
    if not ids:
        return {}
    q = (
        select(Order.need_id, func.sum(Order.qty_accepted))
        .where(Order.need_id.in_(ids), Order.status.not_in(DROPPED))
        .group_by(Order.need_id)
    )
    got = {n: s for n, s in (await db.execute(q)).all() if n is not None}
    return {i: got.get(i) or Decimal(0) for i in ids}


async def sync_need(db: AsyncSession, need_id: uuid.UUID | None) -> Need | None:
    """Close a need its orders now cover, or reopen one they no longer do (while its window is
    still open). Call after the order change is flushed, before commit. Returns the need if it
    just became fulfilled, so the caller can tell its org."""
    if need_id is None:
        return None
    await db.flush()
    need = await db.get(Need, need_id, with_for_update=True)
    if need is None or need.status == "closed":
        return None
    done = (await covered(db, [need_id]))[need_id] >= need.quantity
    if need.status == "open" and done:
        need.status = "fulfilled"
        return need
    if need.status == "fulfilled" and not done and need.window_end > datetime.now(UTC):
        need.status = "open"
    return None


def to_offer(li: Listing, org: Org) -> Offer:
    return Offer(
        listing_id=li.id,
        title_bn=li.title_bn,
        org_name_bn=org.name_bn,
        lat=org.lat,
        lng=org.lng,
        qty=li.qty_remaining,
        unit_price=li.price_per_unit,
        deadline=li.deadline,
        pickup_from=li.pickup_from,
    )


def to_spec(need: Need, org: Org) -> NeedSpec:
    """`org` is the need's own org: matches are measured from its location."""
    return NeedSpec(
        quantity=need.quantity,
        budget=need.max_budget_total,
        window_end=need.window_end,
        modes=need.transport_modes,
        lat=org.lat,
        lng=org.lng,
        radius_km=get_settings().match_radius_km,
        window_start=need.window_start,
    )
