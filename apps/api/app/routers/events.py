"""Event announcements: a restaurant tells nearby recipients about a large offer days ahead
(a wedding, an iftar). Posting it goes through the normal listing flow (listings.create_listing
with event_id), so every food-safety rule still applies."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import trading_org
from app.models import EventAnnouncement, EventInterest, Org
from app.routers.listings import restaurant_org
from app.schemas.events import EventIn, EventOut, MyEventOut, UpcomingEventOut
from app.services.notify import enqueue, send_queued
from app.services.safety_rules import DHAKA
from app.services.transport import near, road_km_sql

router = APIRouter(prefix="/events", tags=["events"])

EARLIEST, LATEST = timedelta(hours=2), timedelta(days=14)
SHOWN_AFTER = timedelta(hours=2)  # an announced event stays listed a while past its time


async def recipient_org(org: Org = Depends(trading_org)) -> Org:
    if org.type == "restaurant":
        raise HTTPException(403, "recipients_only")
    return org


def _nearby(org: Org) -> tuple[ColumnElement[bool], ...]:
    """Approved recipient orgs within the alert radius of `org` (filters on Org)."""
    radius = get_settings().match_radius_km
    return (
        Org.verification_status == "approved",
        Org.type != "restaurant",
        near(org.lat, org.lng, radius),
        road_km_sql(org.lat, org.lng) <= radius,
    )


async def interested_orgs(db: AsyncSession, event_id: uuid.UUID) -> list[uuid.UUID]:
    q = select(EventInterest.org_id).where(EventInterest.event_id == event_id)
    return list((await db.scalars(q)).all())


async def _open_event(db: AsyncSession, event_id: uuid.UUID) -> EventAnnouncement:
    event = await db.get(EventAnnouncement, event_id)
    if event is None:
        raise HTTPException(404, "event_not_found")
    if event.status != "announced":
        raise HTTPException(409, "event_closed")
    return event


@router.post("", status_code=201)
async def announce(
    body: EventIn, org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> EventOut:
    now = datetime.now(UTC)
    if body.expected_at < now + EARLIEST:
        raise HTTPException(422, "event_too_soon")
    if body.expected_at > now + LATEST:
        raise HTTPException(422, "event_too_far")
    event = EventAnnouncement(org_id=org.id, **body.model_dump())
    db.add(event)
    await db.flush()
    recipients = list((await db.scalars(select(Org.id).where(*_nearby(org)))).all())
    when = body.expected_at.astimezone(DHAKA).strftime("%d/%m %H:%M")
    payload = {"org": org.name_bn, "title": body.title_bn, "when": when}
    await enqueue(db, recipients, "event_announced", payload)
    await db.commit()
    await db.refresh(event)
    await send_queued(db)
    return EventOut.model_validate(event)


@router.get("/mine")
async def my_events(
    org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> list[MyEventOut]:
    count = (
        select(func.count()).where(EventInterest.event_id == EventAnnouncement.id).scalar_subquery()
    )
    q = (
        select(EventAnnouncement, count)
        .where(EventAnnouncement.org_id == org.id)
        .order_by(EventAnnouncement.expected_at.desc())
        .limit(100)
    )
    return [
        MyEventOut(**EventOut.model_validate(e).model_dump(), interested=n)
        for e, n in (await db.execute(q)).all()
    ]


@router.get("/upcoming")
async def upcoming(
    org: Org = Depends(recipient_org), db: AsyncSession = Depends(get_session)
) -> list[UpcomingEventOut]:
    """Announced events near the caller, nearest first."""
    now = datetime.now(UTC)
    km = road_km_sql(org.lat, org.lng)
    mine = (
        select(EventInterest.event_id)
        .where(EventInterest.event_id == EventAnnouncement.id, EventInterest.org_id == org.id)
        .exists()
    )
    q = (
        select(EventAnnouncement, Org, km, mine)
        .join(Org, Org.id == EventAnnouncement.org_id)
        .where(
            EventAnnouncement.status == "announced",
            EventAnnouncement.expected_at > now - SHOWN_AFTER,
            Org.verification_status == "approved",
            near(org.lat, org.lng, get_settings().match_radius_km),
            km <= get_settings().match_radius_km,
        )
        .order_by(km, EventAnnouncement.expected_at)
        .limit(100)
    )
    return [
        UpcomingEventOut(
            **EventOut.model_validate(e).model_dump(),
            org_name_bn=host.name_bn,
            org_type=host.type,
            zone=host.zone,
            distance_km=round(d, 1),
            i_am_interested=interested,
        )
        for e, host, d, interested in (await db.execute(q)).all()
    ]


@router.post("/{event_id}/interest", status_code=204)
async def add_interest(
    event_id: uuid.UUID, org: Org = Depends(recipient_org), db: AsyncSession = Depends(get_session)
) -> None:
    await _open_event(db, event_id)
    await db.execute(
        insert(EventInterest).values(event_id=event_id, org_id=org.id).on_conflict_do_nothing()
    )
    await db.commit()


@router.delete("/{event_id}/interest", status_code=204)
async def remove_interest(
    event_id: uuid.UUID, org: Org = Depends(recipient_org), db: AsyncSession = Depends(get_session)
) -> None:
    await _open_event(db, event_id)
    await db.execute(
        delete(EventInterest).where(
            EventInterest.event_id == event_id, EventInterest.org_id == org.id
        )
    )
    await db.commit()


@router.post("/{event_id}/cancel")
async def cancel(
    event_id: uuid.UUID, org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> EventOut:
    event = await db.get(EventAnnouncement, event_id, with_for_update=True)
    if event is None or event.org_id != org.id:
        raise HTTPException(404, "event_not_found")
    if event.status != "announced":
        raise HTTPException(409, "event_closed")
    event.status = "cancelled"
    payload = {"org": org.name_bn, "title": event.title_bn}
    await enqueue(db, await interested_orgs(db, event.id), "event_cancelled", payload)
    await db.commit()
    await send_queued(db)
    return EventOut.model_validate(event)
