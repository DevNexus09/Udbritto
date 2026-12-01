"""PLAN Phase 3: order-lifecycle job, no-show override, suspension cascade, a notification per
transition."""

# ruff: noqa: F811  (orgs is a pytest fixture imported from test_orders)
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import FeeEntry, Listing, Notification, Order, OrderEvent
from tests.test_orders import H, orgs, post_listing, remaining  # noqa: F401

SECRET = "s" * 32


@pytest.fixture(autouse=True)
def _jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "jobs_secret", SECRET)


async def run_lifecycle(client: AsyncClient) -> dict[str, int]:
    r = await client.post("/api/internal/jobs/order-lifecycle", headers={"X-Job-Secret": SECRET})
    assert r.status_code == 200, r.text
    return dict(r.json())


async def order(client: AsyncClient, h: H, lid: str, qty: int = 5) -> str:
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": qty}, headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def step(client: AsyncClient, h: H, oid: str, action: str, body: object = None) -> None:
    r = await client.post(f"/api/orders/{oid}/{action}", json=body, headers=h)
    assert r.status_code == 200, (action, r.text)


async def last_type(db: AsyncSession, org_h: H, client: AsyncClient) -> str | None:
    me = (await client.get("/api/auth/me", headers=org_h)).json()
    q = (
        select(Notification.type)
        .where(Notification.user_id == me["id"])
        .order_by(Notification.id.desc())
        .limit(1)
    )
    return await db.scalar(q)


async def test_lifecycle_rules_with_frozen_time(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)  # 40 portions
    sale = await post_listing(client, rest, price_per_unit=50)
    requested = await order(client, ngo, lid)
    waiting = await order(client, ngo, lid)
    await step(client, rest, waiting, "accept", {"qty": 5})
    picked = await order(client, ngo, sale)
    await step(client, rest, picked, "accept", {"qty": 5})
    await step(client, ngo, picked, "transport", {"mode": "self", "cost": 0})
    await step(client, rest, picked, "transport/accept", {"version": 1})
    await step(client, rest, picked, "ready")
    await step(client, ngo, picked, "picked-up")
    assert await run_lifecycle(client) == {"expired": 0, "no_show": 0, "completed": 0, "rolled": 0}

    # Time passes: both listings' deadlines are 61 min gone, the pickup 25 h old.
    now = datetime.now(UTC)
    await db.execute(update(Listing).values(deadline=now - timedelta(minutes=61)))
    await db.execute(
        update(Order).where(Order.id == picked).values(picked_up_at=now - timedelta(hours=25))
    )
    await db.commit()
    assert await remaining(db, lid) == 30
    assert await run_lifecycle(client) == {"expired": 1, "no_show": 1, "completed": 1, "rolled": 0}
    assert await run_lifecycle(client) == {
        "expired": 0,
        "no_show": 0,
        "completed": 0,
        "rolled": 0,
    }  # idempotent

    got = {
        o.id: o
        for o in (await db.scalars(select(Order).execution_options(populate_existing=True))).all()
    }
    assert got[uuid.UUID(requested)].status == "expired"
    assert await remaining(db, lid) == 35  # the expired request's 5 came back
    w = got[uuid.UUID(waiting)]
    assert (w.status, w.no_show_by) == ("no_show", "recipient")
    p = got[uuid.UUID(picked)]
    assert (p.status, p.qty_received, p.condition, p.auto_completed) == (
        "completed",
        Decimal(5),
        "ok",
        True,
    )
    fee = await db.scalar(select(FeeEntry).where(FeeEntry.order_id == p.id))
    assert fee is not None and fee.food_value == 250

    events = (await db.scalars(select(OrderEvent).where(OrderEvent.actor_kind == "system"))).all()
    assert sorted(e.to_status for e in events) == ["completed", "expired", "no_show"]
    # Both sides hear about it.
    for h in (rest, ngo):
        types = (await client.get("/api/notifications", headers=h)).json()["items"]
        assert {"order_expired", "order_no_show", "order_completed"} <= {n["type"] for n in types}

    # The donor can take the blame within 24 h, not after.
    r = await client.post(f"/api/orders/{waiting}/no-show", json={"party": "donor"}, headers=ngo)
    assert r.json()["detail"] == "wrong_side"
    r = await client.post(f"/api/orders/{waiting}/no-show", json={"party": "donor"}, headers=rest)
    assert (r.json()["no_show_by"], r.json()["events"][-1]["data"]) == ("donor", {"by": "donor"})
    await db.execute(
        update(OrderEvent)
        .where(OrderEvent.order_id == w.id)
        .values(at=datetime.now(UTC) - timedelta(hours=25))
    )
    await db.commit()
    r = await client.post(
        f"/api/orders/{waiting}/no-show", json={"party": "recipient"}, headers=rest
    )
    assert r.json()["detail"] == "too_late"


async def test_suspending_an_org_never_strands_its_orders(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest, ngo, admin = orgs["rest"], orgs["ngo"], orgs["admin"]
    lid = await post_listing(client, rest)
    requested = await order(client, ngo, lid)
    accepted = await order(client, ngo, lid)
    await step(client, rest, accepted, "accept", {"qty": 5})
    assert await remaining(db, lid) == 30

    rest_org = (await client.get("/api/orgs/me", headers=rest)).json()["org"]["id"]
    body = {"action": "suspend", "note": "অভিযোগ"}
    r = await client.post(f"/api/admin/orgs/{rest_org}/review", json=body, headers=admin)
    assert r.status_code == 200, r.text

    o = (await client.get(f"/api/orders/{requested}", headers=ngo)).json()
    assert (o["status"], o["cancel_reason"], o["events"][-1]["actor_kind"]) == (
        "cancelled",
        "org_suspended",
        "admin",
    )
    assert await remaining(db, lid) == 35
    assert await last_type(db, ngo, client) == "order_cancelled"
    # The suspended donor can't act; the recipient can still close the live order.
    r = await client.post(f"/api/orders/{accepted}/cancel", json={"reason": "x" * 3}, headers=rest)
    assert r.json()["detail"] == "org_not_verified"
    await step(client, ngo, accepted, "cancel", {"reason": "দোকান বন্ধ"})


async def test_every_transition_tells_the_other_side(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest, ngo, admin = orgs["rest"], orgs["ngo"], orgs["admin"]
    lid = await post_listing(client, rest)
    oid = await order(client, ngo, lid, 20)
    assert await last_type(db, rest, client) == "order_requested"
    flow: list[tuple[H, str, object, H, str]] = [
        (rest, "accept", {"qty": 20}, ngo, "order_accepted"),
        (ngo, "transport", {"mode": "self", "cost": 0}, rest, "transport_proposed"),
        (rest, "transport/accept", {"version": 1}, ngo, "transport_agreed"),
        (rest, "ready", None, ngo, "order_ready"),
        (ngo, "picked-up", None, rest, "order_picked_up"),
        (ngo, "receive", {"qty_received": 10, "condition": "ok"}, rest, "order_disputed"),
    ]
    for actor, action, body, other, expected in flow:
        before = await last_type(db, actor, client)
        await step(client, actor, oid, action, body)
        assert await last_type(db, other, client) == expected, action
        assert await last_type(db, actor, client) == before, action  # the actor isn't told
    assert await last_type(db, admin, client) == "order_disputed"  # admins see disputes
    r = await client.post(f"/api/admin/orders/{oid}/resolve", json={"note": "ঠিক"}, headers=admin)
    assert r.status_code == 200
    for h in (rest, ngo):
        assert await last_type(db, h, client) == "order_resolved"

    # Decline and messages.
    declined = await order(client, ngo, lid, 2)
    await step(client, rest, declined, "decline", {"reason": "শেষ"})
    assert await last_type(db, ngo, client) == "order_declined"
    for text in ("আসছি", "পৌঁছেছি"):  # two quick messages: one alert
        r = await client.post(f"/api/orders/{oid}/messages", json={"body": text}, headers=ngo)
        assert r.status_code == 201
    me = (await client.get("/api/auth/me", headers=rest)).json()
    q = select(Notification).where(
        Notification.user_id == me["id"], Notification.type == "order_message"
    )
    assert len((await db.scalars(q)).all()) == 1


async def test_lifecycle_rolls_daily_needs(client: AsyncClient) -> None:
    assert (await run_lifecycle(client))["rolled"] == 0
