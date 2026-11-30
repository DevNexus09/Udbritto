"""Called by Cloud Scheduler (PLAN Phase 7), never by users. Guarded by a shared secret."""

import asyncio
import hmac
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.idempotency import KEEP_HOURS
from app.models import AssistantMessage, IdempotencyKey, JobRun, Listing, Notification, Order
from app.services.effects import after_commit
from app.services.notify import notify
from app.services.storage import delete_objects, list_objects


def _secret(x_job_secret: str = Header("")) -> None:
    secret = get_settings().jobs_secret
    if not secret or not hmac.compare_digest(x_job_secret.encode(), secret.encode()):
        raise HTTPException(403, "forbidden")


router = APIRouter(
    prefix="/internal/jobs", tags=["jobs"], include_in_schema=False, dependencies=[Depends(_secret)]
)

# Unauthenticated, for UptimeRobot (free tier can't send headers). Reveals only job staleness.
health_router = APIRouter(prefix="/internal/jobs", tags=["jobs"], include_in_schema=False)

# Every scheduled job and how often Cloud Scheduler runs it (keep in sync with docs/RUNBOOK.md).
INTERVALS = {"deadline-reminders": timedelta(minutes=10), "orphan-photos": timedelta(days=1)}

# Orders still waiting for pickup.
OPEN = ("requested", "accepted", "transport_agreed", "ready_for_pickup")
KEEP = timedelta(days=30)


async def _run(
    db: AsyncSession, name: str, job: Callable[[], Awaitable[dict[str, Any]]]
) -> dict[str, Any]:
    """Run a job and record it in job_runs, whether it succeeds or fails."""
    started = datetime.now(UTC)
    try:
        detail = await job()
    except Exception as e:
        await db.rollback()
        db.add(
            JobRun(
                name=name,
                started_at=started,
                finished_at=datetime.now(UTC),
                ok=False,
                detail={"error": type(e).__name__},
            )
        )
        await db.commit()
        raise
    db.add(
        JobRun(name=name, started_at=started, finished_at=datetime.now(UTC), ok=True, detail=detail)
    )
    await db.commit()
    return detail


@health_router.get("/health", response_model=None)
async def jobs_health(db: AsyncSession = Depends(get_session)) -> dict[str, str] | JSONResponse:
    """503 if any job's last good run is older than twice its interval."""
    q = (
        select(JobRun.name, func.max(JobRun.finished_at))
        .where(JobRun.ok.is_(True))
        .group_by(JobRun.name)
    )
    last: dict[str, datetime] = {n: t for n, t in (await db.execute(q)).all() if t}
    now = datetime.now(UTC)
    out = {
        n: "ok" if n in last and now - last[n] <= 2 * every else "stale"
        for n, every in INTERVALS.items()
    }
    return out if "stale" not in out.values() else JSONResponse(out, status_code=503)


@router.post("/deadline-reminders")
async def deadline_reminders(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "deadline-reminders", lambda: _deadline_reminders(db))


async def _deadline_reminders(db: AsyncSession) -> dict[str, Any]:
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
    await db.execute(
        delete(IdempotencyKey).where(IdempotencyKey.created_at < now - timedelta(hours=KEEP_HOURS))
    )
    await db.commit()
    for order_id, recipient_id, donor_id, title in rows:
        await after_commit(
            notify(
                db,
                [recipient_id, donor_id],
                "deadline_soon",
                {"title": title, "order_id": str(order_id)},
            )
        )
    return {"reminded": len(rows)}


@router.post("/orphan-photos")
async def orphan_photos(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "orphan-photos", lambda: _orphan_photos(db))


async def _orphan_photos(db: AsyncSession) -> dict[str, Any]:
    """Daily: delete listing photos uploaded over 24 h ago that no listing uses."""
    bucket = get_settings().r2_photos_bucket
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    objects = await asyncio.to_thread(list_objects, bucket, "listings/")
    old = [k for k, at in objects if at < cutoff]
    used: set[str] = set()
    for i in range(0, len(old), 1000):
        chunk = old[i : i + 1000]
        rows = await db.scalars(select(Listing.photos).where(Listing.photos.overlap(chunk)))
        used.update(k for photos in rows for k in photos)
    gone = [k for k in old if k not in used]
    if gone:
        await asyncio.to_thread(delete_objects, bucket, gone)
    return {"checked": len(old), "deleted": len(gone)}
