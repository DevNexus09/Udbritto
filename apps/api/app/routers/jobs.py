"""Called by Cloud Scheduler (PLAN Phase 7), never by users. Guarded by a shared secret."""

import hmac
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import AssistantMessage, Listing, Notification, Order
from app.services.notify import notify


def _secret(x_job_secret: str = Header("")) -> None:
    secret = get_settings().jobs_secret
    if not secret or not hmac.compare_digest(x_job_secret.encode(), secret.encode()):
        raise HTTPException(403, "forbidden")


router = APIRouter(
    prefix="/internal/jobs", tags=["jobs"], include_in_schema=False, dependencies=[Depends(_secret)]
)

# Orders still waiting for pickup.
OPEN = ("requested", "accepted", "transport_agreed", "ready_for_pickup")
KEEP = timedelta(days=30)


@router.post("/deadline-reminders")
async def deadline_reminders(db: AsyncSession = Depends(get_session)) -> dict[str, int]:
    """Every 10 min: remind both sides 30 min before the listing deadline, then purge old rows."""
    now = datetime.now(UTC)
    # Claimed in one UPDATE, so overlapping runs never remind the same order twice.
    rows = (
        await db.execute(
            update(Order)
            .where(
                Order.listing_id == Listing.id,
                Order.status.in_(OPEN),
                Order.reminded_at.is_(None),
                Listing.deadline > now,
                Listing.deadline <= now + timedelta(minutes=30),
            )
            .values(reminded_at=now)
            .returning(Order.id, Order.recipient_org_id, Listing.org_id, Listing.title_bn)
        )
    ).all()
    await db.execute(delete(AssistantMessage).where(AssistantMessage.created_at < now - KEEP))
    await db.execute(delete(Notification).where(Notification.created_at < now - KEEP))
    await db.commit()
    for order_id, recipient_id, donor_id, title in rows:
        await notify(
            db,
            [recipient_id, donor_id],
            "deadline_soon",
            {"title": title, "order_id": str(order_id)},
        )
    return {"reminded": len(rows)}
