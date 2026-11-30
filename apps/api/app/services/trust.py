"""Trust score and the no-show request block (PLAN T3).

score = Bayesian average of stars (prior 4.0, weight 5) x completion rate over the last 90 days,
where completion = completed / (completed + own no-shows + own cancels after accept).
Three recipient no-shows in 30 days block new requests for 7 days; only a new no-show sets the
block (so an admin clear sticks), and it lifts once the 30-day count drops below 3.
"""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, Order, Org, Rating

PRIOR, WEIGHT = Decimal("4.0"), 5
WINDOW = timedelta(days=90)
NO_SHOW_WINDOW = timedelta(days=30)
BLOCK_AFTER = 3
BLOCK_FOR = timedelta(days=7)


def score(stars_sum: int, n: int, completion: float | None) -> Decimal:
    bayes = (PRIOR * WEIGHT + stars_sum) / (WEIGHT + n)
    return (bayes * Decimal(str(completion if completion is not None else 1))).quantize(
        Decimal("0.01")
    )


async def stats(db: AsyncSession, org_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    stars_sum, n = (
        await db.execute(
            select(func.coalesce(func.sum(Rating.stars), 0), func.count()).where(
                Rating.ratee_org_id == org_id
            )
        )
    ).one()
    donor, recipient = Listing.org_id == org_id, Order.recipient_org_id == org_id
    own_no_show = and_(
        Order.status == "no_show",
        or_(
            and_(donor, Order.no_show_by == "donor"),
            and_(recipient, Order.no_show_by == "recipient"),
        ),
    )
    completed, no_shows, late_cancels, recent_no_shows = (
        await db.execute(
            select(
                func.count().filter(Order.status == "completed"),
                func.count().filter(own_no_show),
                func.count().filter(
                    Order.status == "cancelled",
                    Order.cancelled_by == org_id,
                    Order.accepted_at.is_not(None),
                ),
                func.count().filter(
                    Order.status == "no_show",
                    recipient,
                    Order.no_show_by == "recipient",
                    Listing.deadline >= now - NO_SHOW_WINDOW,
                ),
            )
            .select_from(Order)
            .join(Listing, Listing.id == Order.listing_id)
            .where(or_(donor, recipient), Order.created_at >= now - WINDOW)
        )
    ).one()
    total = completed + no_shows + late_cancels
    completion = completed / total if total else None
    return {
        "trust_score": score(stars_sum, n, completion),
        "ratings_count": n,
        "completion_rate": completion,
        "no_shows_30d": recent_no_shows,
    }


async def recompute(
    db: AsyncSession, org_id: uuid.UUID, now: datetime, block: bool = False
) -> None:
    """Refresh the org's stored trust fields. `block=True` only right after a recipient
    no-show. The caller commits."""
    org = await db.get(Org, org_id, with_for_update=True)
    if org is None:
        return
    s = await stats(db, org_id, now)
    org.trust_score, org.ratings_count = s["trust_score"], s["ratings_count"]
    org.no_show_count_30d = s["no_shows_30d"]
    if org.no_show_count_30d < BLOCK_AFTER:
        org.request_blocked_until = None
    elif block:
        org.request_blocked_until = now + BLOCK_FOR


async def top_tags(db: AsyncSession, org_id: uuid.UUID, k: int = 3) -> list[str]:
    tag = func.unnest(Rating.tags).label("tag")
    sub = select(tag).where(Rating.ratee_org_id == org_id).subquery()
    q = select(sub.c.tag).group_by(sub.c.tag).order_by(func.count().desc(), sub.c.tag).limit(k)
    return list((await db.scalars(q)).all())
