# ruff: noqa: F401, F811  (orgs is a pytest fixture imported from test_orders)
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from pywebpush import WebPushException  # type: ignore[import-untyped]
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Notification, NotifyOutbox, PushSubscription
from app.services import notify
from tests.test_needs import need
from tests.test_orders import H, orgs, post_listing

SUB = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
    "keys": {"p256dh": "k", "auth": "a"},
}


async def bell(client: AsyncClient, h: H, lang: str = "bn") -> list[dict[str, object]]:
    r = await client.get(f"/api/notifications?lang={lang}", headers=h)
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


def types(items: list[dict[str, object]]) -> list[object]:
    return [n["type"] for n in items]


@pytest.fixture
def pushed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, str]]]:
    """Fake push service: records (endpoint, payload); endpoints containing 'gone' return 410."""
    sent: list[tuple[str, dict[str, str]]] = []

    def fake(sub: dict[str, object], data: str, **_: object) -> None:
        endpoint = str(sub["endpoint"])
        if "gone" in endpoint:
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))
        sent.append((endpoint, json.loads(data)))

    monkeypatch.setattr("app.services.notify.webpush", fake)
    monkeypatch.setattr(get_settings(), "vapid_private_key", "test-key")
    return sent


async def test_order_events_reach_the_other_side(
    client: AsyncClient,
    orgs: dict[str, H],
) -> None:
    rest, ngo, ngo2 = orgs["rest"], orgs["ngo"], orgs["ngo2"]
    assert types(await bell(client, ngo)) == ["verification"]  # from the fixture's approval

    assert (await client.post("/api/needs", json=need(quantity=30), headers=ngo)).status_code == 201
    lid = await post_listing(client, rest)  # 40 portions, covers the need on its own
    assert types(await bell(client, ngo))[0] == "need_match"
    assert types(await bell(client, ngo2)) == ["verification"]  # no need, no alert

    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 30}, headers=ngo)
    oid = r.json()["id"]
    await client.post(f"/api/orders/{oid}/accept", json={"qty": 30}, headers=rest)
    await client.post(f"/api/orders/{oid}/transport", json={"mode": "self", "cost": 0}, headers=ngo)

    assert types(await bell(client, rest))[:2] == ["transport_proposed", "order_requested"]
    top = (await bell(client, ngo, "en"))[0]
    assert (top["type"], top["url"], top["read_at"]) == ("order_accepted", f"/orders/{oid}", None)
    assert top["body"] == 'ভোজ রেস্তোরাঁ accepted your request for "চিকেন বিরিয়ানি"'
    assert all(n["type"] in ("verification",) for n in await bell(client, ngo2))

    async def unread(h: H) -> int:
        return int((await client.get("/api/notifications/unread-count", headers=h)).json()["count"])

    n = await unread(ngo)
    assert n == len(await bell(client, ngo))
    r = await client.post(f"/api/notifications/{top['id']}/read", headers=ngo)
    assert (r.status_code, await unread(ngo)) == (204, n - 1)
    r = await client.post(f"/api/notifications/{top['id']}/read", headers=rest)
    assert r.status_code == 404  # not theirs
    assert (await client.post("/api/notifications/read-all", headers=ngo)).status_code == 204
    assert all(n["read_at"] for n in await bell(client, ngo)) and await unread(ngo) == 0


async def test_push_respects_mutes_and_drops_dead_subscriptions(
    client: AsyncClient,
    orgs: dict[str, H],
    pushed: list[tuple[str, dict[str, str]]],
    db: AsyncSession,
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    gone = {**SUB, "endpoint": "https://fcm.googleapis.com/fcm/send/gone"}
    for body in (SUB, gone):
        r = await client.post("/api/notifications/subscriptions", json=body, headers=rest)
        assert r.status_code == 204, r.text
    r = await client.put("/api/notifications/prefs", json={"muted": ["need_match"]}, headers=rest)
    assert r.json() == {"muted": ["need_match"], "email_fallback": True}
    assert (await client.get("/api/notifications/prefs", headers=rest)).json() == r.json()

    lid = await post_listing(client, rest)
    await client.post("/api/orders", json={"listing_id": lid, "qty": 5}, headers=ngo)
    assert [(e, p["tag"], p["title"]) for e, p in pushed] == [
        (SUB["endpoint"], "order_requested", "নতুন অনুরোধ")
    ]
    count = await db.scalar(select(func.count()).select_from(PushSubscription))
    assert count == 1  # the 410 one was deleted

    await client.put("/api/notifications/prefs", json={"muted": ["order_requested"]}, headers=rest)
    await client.post("/api/orders", json={"listing_id": lid, "qty": 5}, headers=orgs["ngo2"])
    assert len(pushed) == 1  # muted: bell only
    assert types(await bell(client, rest))[:2] == ["order_requested", "order_requested"]

    # Re-subscribing the same device moves it to the new user.
    await client.post("/api/notifications/subscriptions", json=SUB, headers=ngo)
    assert await db.scalar(select(func.count()).select_from(PushSubscription)) == 1


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",
        "https://169.254.169.254/latest",
        "https://fcm.googleapis.com.evil.com/x",
        "https://evilfcm.googleapis.com.attacker.io/x",
    ],
)
async def test_subscription_rejects_unknown_push_hosts(
    client: AsyncClient,
    orgs: dict[str, H],
    endpoint: str,
) -> None:
    body = {**SUB, "endpoint": endpoint}
    r = await client.post("/api/notifications/subscriptions", json=body, headers=orgs["ngo"])
    assert r.status_code == 422


async def test_deadline_reminders_job(
    client: AsyncClient,
    orgs: dict[str, H],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    url = "/api/internal/jobs/deadline-reminders"
    assert (await client.post(url)).status_code == 403  # jobs disabled without a secret
    secret = "s" * 32
    monkeypatch.setattr(get_settings(), "jobs_secret", secret)
    assert (await client.post(url, headers={"X-Job-Secret": "wrong"})).status_code == 403

    soon = (datetime.now(UTC) + timedelta(minutes=20)).isoformat()
    later = await post_listing(client, rest)
    lid = await post_listing(client, rest, deadline=soon)
    oids = []
    for listing in (lid, lid, later, lid):
        r = await client.post("/api/orders", json={"listing_id": listing, "qty": 2}, headers=ngo)
        oids.append(r.json()["id"])
    for oid in oids[:3]:  # the last one stays requested: no reminder for an unaccepted order
        await client.post(f"/api/orders/{oid}/accept", json={"qty": 2}, headers=rest)

    # Queuing the first order's reminder fails: it stays unreminded, the second still goes out.
    real = notify.enqueue

    async def flaky(
        db: AsyncSession, org_ids: list[object], type_: str, payload: dict[str, str]
    ) -> None:
        if payload.get("order_id") == oids[0]:
            raise RuntimeError("boom")
        await real(db, org_ids, type_, payload)  # type: ignore[arg-type]

    monkeypatch.setattr("app.routers.jobs.enqueue", flaky)
    r = await client.post(url, headers={"X-Job-Secret": secret})
    assert r.json() == {"reminded": 1}
    for h in (rest, ngo):
        assert types(await bell(client, h))[0] == "deadline_soon"
    monkeypatch.setattr("app.routers.jobs.enqueue", real)
    r = await client.post(url, headers={"X-Job-Secret": secret})
    assert r.json() == {"reminded": 1}  # the one that failed
    r = await client.post(url, headers={"X-Job-Secret": secret})
    assert r.json() == {"reminded": 0}  # never twice


async def test_failing_delivery_keeps_success_and_is_retried(
    client: AsyncClient, orgs: dict[str, H], monkeypatch: pytest.MonkeyPatch, db: AsyncSession
) -> None:
    async def broken(*_: object) -> None:
        raise RuntimeError("db hiccup")

    monkeypatch.setattr("app.routers.listings.alert_needs", broken)
    lid = await post_listing(client, orgs["rest"])  # alert_needs raises, listing still created

    # The push service throws (bad key, network...): the order still goes through.
    def bad_push(*_: object, **__: object) -> None:
        raise ValueError("bad key")

    monkeypatch.setattr(get_settings(), "vapid_private_key", "test-key")
    monkeypatch.setattr("app.services.notify.webpush", bad_push)
    await client.post("/api/notifications/subscriptions", json=SUB, headers=orgs["rest"])
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=orgs["ngo"])
    assert r.status_code == 201, r.text
    box = (await db.scalars(select(NotifyOutbox).where(NotifyOutbox.channel == "push"))).one()
    assert (box.attempts, box.sent_at, box.last_error) == (1, None, "PushFailed")

    # The drain job retries it once due, and marks it sent.
    sent: list[str] = []
    monkeypatch.setattr("app.services.notify.webpush", lambda sub, data, **_: sent.append(data))
    monkeypatch.setattr(get_settings(), "jobs_secret", "s" * 32)
    drain = "/api/internal/jobs/notify-drain"
    assert (await client.post(drain, headers={"X-Job-Secret": "s" * 32})).json() == {"sent": 0}
    box.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    assert (await client.post(drain, headers={"X-Job-Secret": "s" * 32})).json() == {"sent": 1}
    await db.refresh(box)
    assert box.sent_at is not None and len(sent) == 1

    # A total failure of delivery itself is swallowed too.
    monkeypatch.setattr("app.services.notify.deliver", broken)
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=orgs["ngo"])
    assert r.status_code == 201, r.text


async def test_email_only_when_there_is_no_push(
    client: AsyncClient,
    orgs: dict[str, H],
    pushed: list[tuple[str, dict[str, str]]],
    db: AsyncSession,
) -> None:
    rest, ngo, ngo2 = orgs["rest"], orgs["ngo"], orgs["ngo2"]
    await client.post("/api/notifications/subscriptions", json=SUB, headers=rest)
    lid = await post_listing(client, rest)
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=ngo)
    await client.post(f"/api/orders/{r.json()['id']}/accept", json={"qty": 2}, headers=rest)

    async def channels(h: H) -> list[str]:
        me = (await client.get("/api/auth/me", headers=h)).json()
        q = (
            select(NotifyOutbox.channel)
            .join(Notification, Notification.id == NotifyOutbox.notification_id)
            .where(NotifyOutbox.user_id == me["id"], Notification.type.like("order_%"))
        )
        return sorted((await db.scalars(q)).all())

    assert await channels(rest) == ["push"]  # order_requested: pushed, no email
    assert await channels(ngo) == ["email"]  # order_accepted: no device, so email

    # Opted out: bell only.
    await client.put(
        "/api/notifications/prefs", json={"muted": [], "email_fallback": False}, headers=ngo2
    )
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=ngo2)
    await client.post(f"/api/orders/{r.json()['id']}/accept", json={"qty": 2}, headers=rest)
    assert await channels(ngo2) == []
    assert types(await bell(client, ngo2))[0] == "order_accepted"


def test_render_never_raises() -> None:
    title, body, url = notify.render("order_accepted", {"order_id": "x"}, "en")
    assert (title, url) == ("Request accepted", "/orders/x")
    assert body == '… accepted your request for "…"'
    assert notify.render("no_such_type", {}, "bn") == ("উদ্বৃত্ত", "", "/")
    for t in notify.TYPES:  # every type has text in both languages
        assert notify.TEXT[t]["bn"] and notify.TEXT[t]["en"]
