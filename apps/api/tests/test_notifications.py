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
from app.models import PushSubscription
from tests.test_needs import need
from tests.test_orders import H, orgs, post_listing

SUB = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
    "keys": {"p256dh": "k", "auth": "a"},
}


async def bell(client: AsyncClient, h: H, lang: str = "bn") -> list[dict[str, object]]:
    r = await client.get(f"/api/notifications?lang={lang}", headers=h)
    assert r.status_code == 200, r.text
    return list(r.json())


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

    assert (await client.post("/api/notifications/read", headers=ngo)).status_code == 204
    assert all(n["read_at"] for n in await bell(client, ngo))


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
    assert r.json() == {"muted": ["need_match"]}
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
    for listing in (lid, later):
        await client.post("/api/orders", json={"listing_id": listing, "qty": 2}, headers=ngo)

    r = await client.post(url, headers={"X-Job-Secret": secret})
    assert r.json() == {"reminded": 1}
    for h in (rest, ngo):
        assert types(await bell(client, h))[0] == "deadline_soon"
    r = await client.post(url, headers={"X-Job-Secret": secret})
    assert r.json() == {"reminded": 0}  # never twice


async def test_failing_notify_after_commit_keeps_success(
    client: AsyncClient, orgs: dict[str, H], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: object) -> None:
        raise RuntimeError("push service down")

    monkeypatch.setattr("app.routers.orders.notify", broken)
    monkeypatch.setattr("app.routers.listings.alert_needs", broken)
    lid = await post_listing(client, orgs["rest"])  # alert_needs raises, listing still created
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=orgs["ngo"])
    assert r.status_code == 201, r.text
