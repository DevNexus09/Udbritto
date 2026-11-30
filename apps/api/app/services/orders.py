"""Order status changes (PLAN R6, N1). Every change goes through `transition`, which writes the
order_events row and queues the counterparty's notification in the caller's transaction.
The caller commits, then calls `send_queued`."""

import uuid
from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, Order, OrderEvent, Org, User
from app.services.notify import enqueue

Actor = Literal["donor", "recipient", "admin", "system"]

# Live orders: contacts and the exact pin are shown only in these (PLAN R5).
LIVE = ("accepted", "transport_agreed", "ready_for_pickup", "picked_up")

NOTIFY_ON = {
    "requested": "order_requested",
    "accepted": "order_accepted",
    "declined": "order_declined",
    "cancelled": "order_cancelled",
    "transport_agreed": "transport_agreed",
    "ready_for_pickup": "order_ready",
    "picked_up": "order_picked_up",
    "completed": "order_completed",
    "disputed": "order_disputed",
    "resolved": "order_resolved",
    "expired": "order_expired",
    "no_show": "order_no_show",
}


async def transition(
    db: AsyncSession,
    order: Order,
    to: str,
    actor: Actor,
    user_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Move `order` to `to` (checks are the caller's), log it, and tell the other side.
    A new order (status not set yet) logs from_status = None."""
    before = order.status  # read first: flushing a new order fills in its default status
    await db.flush()  # a new order must exist before its event row
    db.add(
        OrderEvent(
            order_id=order.id,
            actor_kind=actor,
            actor_user_id=user_id,
            from_status=before,
            to_status=to,
            data=data or {},
        )
    )
    order.status = to
    await tell(db, order, NOTIFY_ON[to], actor)
    if to == "completed":  # both sides are asked to rate (PLAN T2)
        donor_id = await db.scalar(select(Listing.org_id).where(Listing.id == order.listing_id))
        payload = {"title": order.title_snapshot, "order_id": str(order.id)}
        both = [o for o in (donor_id, order.recipient_org_id) if o]
        await enqueue(db, both, "rating_request", payload)


async def tell(db: AsyncSession, order: Order, type_: str, actor: Actor) -> None:
    """Queue `type_` for the party that didn't act (both for admin/system changes; admins
    too for disputes)."""
    donor_id = await db.scalar(select(Listing.org_id).where(Listing.id == order.listing_id))
    acting = {"donor": donor_id, "recipient": order.recipient_org_id}.get(actor)
    to = [o for o in (donor_id, order.recipient_org_id) if o and o != acting]
    name = await db.scalar(select(Org.name_bn).where(Org.id == acting)) if acting else ""
    admins = None
    if type_ == "order_disputed":
        admins = list((await db.scalars(select(User.id).where(User.is_admin))).all())
    payload = {"org": name or "", "title": order.title_snapshot, "order_id": str(order.id)}
    await enqueue(db, to, type_, payload, admins)


async def release(db: AsyncSession, order: Order) -> None:
    """Give the claimed portions back to the listing."""
    qty = order.qty_accepted if order.qty_accepted is not None else order.qty_requested
    await db.execute(
        update(Listing)
        .where(Listing.id == order.listing_id)
        .values(qty_remaining=Listing.qty_remaining + qty)
    )
