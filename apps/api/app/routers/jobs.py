"""Called by Cloud Scheduler (PLAN Phase 7), never by users. Guarded by a shared secret."""

import asyncio
import hmac
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import sentry_sdk
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.idempotency import KEEP_HOURS
from app.models import (
    AssistantMessage,
    IdempotencyKey,
    JobRun,
    Listing,
    ListingTemplate,
    Notification,
    Order,
    Org,
)
from app.services.fees import issue_invoices, record_fee
from app.services.needs import roll_needs, sync_need
from app.services.notify import deliver, enqueue, send_queued
from app.services.orders import release, transition
from app.services.safety_rules import DHAKA
from app.services.storage import delete_objects, list_objects
from app.services.trust import recompute

log = logging.getLogger(__name__)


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
INTERVALS = {
    "deadline-reminders": timedelta(minutes=10),
    "orphan-photos": timedelta(days=1),
    "order-lifecycle": timedelta(minutes=10),
    "notify-drain": timedelta(minutes=1),
    "monthly-invoices": timedelta(days=31),
    "trust-scores": timedelta(days=1),
    "listing-reminders": timedelta(minutes=15),
}

# Accepted orders still waiting for pickup.
WAITING = ("accepted", "transport_agreed", "ready_for_pickup")
KEEP = timedelta(days=30)
PURGE_BATCH = 5000
NO_SHOW_AFTER = timedelta(minutes=60)  # past the listing deadline
AUTO_COMPLETE_AFTER = timedelta(hours=24)  # after pickup, without a receipt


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
    """Every 10 min: remind both sides of accepted orders 30 min before the listing deadline,
    then purge old rows. Each order is marked reminded in the same savepoint as its
    notification, so one failure neither blocks nor silently swallows the others."""
    now = datetime.now(UTC)
    due = (
        (
            await db.execute(
                select(Order.id)
                .join(Listing, Listing.id == Order.listing_id)
                .where(
                    Order.status.in_(WAITING),
                    Order.reminded_at.is_(None),
                    Listing.deadline > now,
                    Listing.deadline <= now + timedelta(minutes=30),
                )
            )
        )
        .scalars()
        .all()
    )
    reminded = 0
    for order_id in due:
        try:
            async with db.begin_nested():
                row = (
                    await db.execute(
                        select(Order, Listing.org_id)
                        .join(Listing, Listing.id == Order.listing_id)
                        .where(Order.id == order_id, Order.reminded_at.is_(None))
                        .with_for_update(of=Order, skip_locked=True)  # overlapping runs skip it
                    )
                ).first()
                if row is None:
                    continue
                order, donor_id = row
                order.reminded_at = now
                payload = {"title": order.title_snapshot, "order_id": str(order.id)}
                await enqueue(db, [order.recipient_org_id, donor_id], "deadline_soon", payload)
            reminded += 1
        except Exception as e:  # noqa: BLE001 — this order is retried on the next run
            log.exception("reminder failed")
            sentry_sdk.capture_exception(e)
    await db.commit()
    await send_queued(db)
    await _purge(db, AssistantMessage, AssistantMessage.created_at < now - KEEP)
    await _purge(db, Notification, Notification.created_at < now - KEEP)
    await db.execute(
        delete(IdempotencyKey).where(IdempotencyKey.created_at < now - timedelta(hours=KEEP_HOURS))
    )
    await db.commit()
    return {"reminded": reminded}


async def _purge(db: AsyncSession, model: Any, where: Any) -> None:
    """Delete in batches, so a big backlog never holds one long lock."""
    while True:
        ids = select(model.id).where(where).limit(PURGE_BATCH).scalar_subquery()
        n = (await db.execute(delete(model).where(model.id.in_(ids)))).rowcount  # type: ignore[attr-defined]
        await db.commit()
        if n < PURGE_BATCH:
            return


@router.post("/listing-reminders")
async def listing_reminders(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "listing-reminders", lambda: _listing_reminders(db, datetime.now(UTC)))


async def _listing_reminders(db: AsyncSession, now: datetime) -> dict[str, Any]:
    """Every 15 min: remind restaurants of regular offers due today. Weekday and time are
    Dhaka-local, and last_reminded_on (a Dhaka date) makes it fire once per day."""
    local = now.astimezone(DHAKA)
    today = local.date()
    due = (
        await db.scalars(
            select(ListingTemplate)
            .where(
                ListingTemplate.active.is_(True),
                ListingTemplate.weekdays.op("&")(1 << today.weekday()) != 0,
                ListingTemplate.remind_at <= local.time(),
                ListingTemplate.last_reminded_on.is_distinct_from(today),
            )
            .with_for_update(skip_locked=True)  # overlapping runs skip rows already taken
        )
    ).all()
    for t in due:
        t.last_reminded_on = today
        payload = {"title": t.title_bn, "template_id": str(t.id)}
        await enqueue(db, [t.org_id], "listing_reminder", payload)
    await db.commit()
    await send_queued(db)
    return {"reminded": len(due)}


@router.post("/order-lifecycle")
async def order_lifecycle(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "order-lifecycle", lambda: _order_lifecycle(db, datetime.now(UTC)))


async def _order_lifecycle(db: AsyncSession, now: datetime) -> dict[str, Any]:
    """Every 10 min (PLAN R4), so no order stays open past deadline + 25 h:
    requested past the deadline → expired (portions released);
    accepted… past deadline + 60 min → no_show (blamed on the recipient; the donor can override);
    picked_up 24 h without a receipt → completed as received in full, and billed;
    daily needs past their window → the same window the next day."""
    rules = {
        "expired": (Order.status == "requested", Listing.deadline <= now),
        "no_show": (Order.status.in_(WAITING), Listing.deadline <= now - NO_SHOW_AFTER),
        "completed": (
            Order.status == "picked_up",
            Order.picked_up_at <= now - AUTO_COMPLETE_AFTER,
        ),
    }
    out = {}
    for to, where in rules.items():
        # shortcut: 500 orders per rule per run; the next run takes the rest.
        rows = (
            await db.execute(
                select(Order, Listing)
                .join(Listing, Listing.id == Order.listing_id)
                .where(*where)
                .order_by(Order.id)
                .limit(500)
                .with_for_update(of=Order, skip_locked=True)
            )
        ).all()
        for order, listing in rows:
            data: dict[str, Any] = {}
            if to == "expired":
                await release(db, order)
            elif to == "no_show":
                order.no_show_by = data["by"] = "recipient"
            else:
                order.qty_received = qty = order.qty_accepted or Decimal(0)  # set on accept
                order.condition = "ok"
                order.received_at = now
                order.auto_completed = data["auto"] = True
                await record_fee(db, order, listing, qty)
            await transition(db, order, to, "system", None, data)
            await sync_need(db, order.need_id)
            if to == "no_show":
                await recompute(db, order.recipient_org_id, now, block=True)
        await db.commit()
        await send_queued(db)
        out[to] = len(rows)
    out["rolled"] = await roll_needs(db, now)  # daily needs whose window passed
    await db.commit()
    return out


@router.post("/trust-scores")
async def trust_scores(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "trust-scores", lambda: _trust_scores(db))


async def _trust_scores(db: AsyncSession) -> dict[str, Any]:
    """Nightly: age the 30/90-day windows in every approved org's trust fields.
    shortcut: one pass over all approved orgs; batch it if orgs pass ~5k."""
    now = datetime.now(UTC)
    ids = (await db.scalars(select(Org.id).where(Org.verification_status == "approved"))).all()
    for org_id in ids:
        await recompute(db, org_id, now)
    await db.commit()
    return {"orgs": len(ids)}


@router.post("/notify-drain")
async def notify_drain(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "notify-drain", lambda: _drain(db))


async def _drain(db: AsyncSession) -> dict[str, Any]:
    """Every minute: retry push/email deliveries that failed or weren't tried yet."""
    return {"sent": await deliver(db)}


@router.post("/monthly-invoices")
async def monthly_invoices(db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await _run(db, "monthly-invoices", lambda: _monthly_invoices(db))


async def _monthly_invoices(db: AsyncSession) -> dict[str, Any]:
    """1st of the month, 03:00 Dhaka: issue last month's invoices. Idempotent."""
    return {"issued": await issue_invoices(db, datetime.now(UTC))}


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
