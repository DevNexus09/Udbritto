"""Need fulfilment (PLAN M1): orders placed for a need count towards it once accepted."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Listing, Need, Order, Org
from app.services.matching import NeedSpec, Offer

# Orders that no longer count towards their need.
DROPPED = ("declined", "cancelled", "expired", "no_show")  # food that never reached the need
DAY = timedelta(days=1)


async def covered(db: AsyncSession, need_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """Accepted quantity of each need's live orders. A daily need counts only orders made
    since its previous window ended (windows are at most a day), so food arranged in the
    afternoon counts towards that evening, and yesterday's orders stop counting."""
    ids = list(need_ids)
    if not ids:
        return {}
    q = (
        select(Order.need_id, func.sum(Order.qty_accepted))
        .join(Need, Need.id == Order.need_id)
        .where(
            Order.need_id.in_(ids),
            Order.status.not_in(DROPPED),
            or_(~Need.repeat_daily, Order.created_at > Need.window_end - DAY),
        )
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


async def roll_needs(db: AsyncSession, now: datetime) -> int:
    """Move each daily need whose window has passed to the next day it is still ahead, keeping
    its hours and length (Dhaka has no DST, so whole days in UTC are whole days there), and
    open it again for alerts and orders. The caller commits."""
    q = (
        select(Need)
        .where(
            Need.status.in_(("open", "fulfilled")),
            Need.repeat_daily,
            Need.window_end <= now,
        )
        .with_for_update(skip_locked=True)
        .limit(500)
    )
    due = (await db.scalars(q)).all()
    for need in due:
        shift = ((now - need.window_end) // DAY + 1) * DAY
        need.window_start += shift
        need.window_end += shift
        need.status = "open"
        need.alerted_at = None
    await db.flush()
    return len(due)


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
