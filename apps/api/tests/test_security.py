"""Phase 9 security suite: auth on every route, org scoping, privacy, rate limits."""

import json
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.ratelimit import RateLimit
from app.services.assistant import Tools
from tests.test_fees import deliver
from tests.test_listings import meal
from tests.test_needs import need
from tests.test_orders import H, orgs, post_listing  # noqa: F401  (fixture)
from tests.test_orgs import ADMIN, login

# Reachable without a token, on purpose.
PUBLIC = {
    "/api/health",
    "/api/health/ready",
    "/api/auth/signup",
    "/api/auth/login",
    "/api/auth/email/verify",
    "/api/auth/password/forgot",
    "/api/auth/password/reset",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/impact",
    "/api/notifications/push-config",
}
FILL = {"month": "2026-11", "storage": "hot_held", "mode": "cng"}
ZERO = "00000000-0000-0000-0000-000000000000"


def routes() -> list[tuple[str, str]]:
    """Every documented route plus the hidden job ones, with path params filled in."""
    paths = app.openapi()["paths"]
    out = [("POST", "/api/internal/jobs/deadline-reminders")]
    for path, ops in paths.items():
        if path not in PUBLIC:
            path = re.sub(r"\{(\w+)\}", lambda m: FILL.get(m[1], ZERO), path)
            out += [(m.upper(), path) for m in ops]
    assert len(out) > 50  # guards against the sweep silently covering nothing
    return out


async def test_every_route_needs_auth(client: AsyncClient) -> None:
    for method, path in routes():
        r = await client.request(method, path, json={})
        want = 403 if path.startswith("/api/internal/") else 401  # jobs: shared secret
        assert r.status_code == want, (method, path, r.status_code)


async def test_admin_routes_refuse_members(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
) -> None:
    for method, path in routes():
        if path.startswith("/api/admin/"):
            r = await client.request(method, path, json={}, headers=orgs["rest"])
            assert r.status_code == 403, (method, path)


async def test_other_orgs_data_is_unreachable(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
) -> None:
    rest, ngo, outsider = orgs["rest"], orgs["ngo"], orgs["ngo2"]
    lid = await post_listing(client, rest)
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 5}, headers=ngo)
    oid = r.json()["id"]
    r = await client.post("/api/needs", json=need(), headers=ngo)
    assert r.status_code == 201, r.text
    nid = r.json()["id"]

    for method, path, body in (
        ("GET", f"/api/orders/{oid}", None),
        ("GET", f"/api/orders/{oid}/messages", None),
        ("POST", f"/api/orders/{oid}/messages", {"body": "hi"}),
        ("POST", f"/api/orders/{oid}/accept", {"qty": 5}),
        ("POST", f"/api/orders/{oid}/decline", {"reason": None}),
        ("POST", f"/api/orders/{oid}/cancel", {"reason": "late"}),
        ("POST", f"/api/orders/{oid}/transport", {"mode": "self", "cost": 0}),
        ("POST", f"/api/orders/{oid}/photo", {"content_type": "image/jpeg"}),
        ("POST", f"/api/needs/{nid}/close", None),
        ("GET", f"/api/needs/{nid}/matches", None),
    ):
        r = await client.request(method, path, json=body, headers=outsider)
        assert r.status_code == 404, (path, r.text)
    rest2 = orgs["rest2"]  # another restaurant can't edit or withdraw rest's listing
    assert (await client.put(f"/api/listings/{lid}", json=meal(), headers=rest2)).status_code == 404
    assert (await client.post(f"/api/listings/{lid}/withdraw", headers=rest2)).status_code == 404
    assert (await client.get("/api/orders", headers=outsider)).json() == []
    assert (await client.get("/api/needs/mine", headers=outsider)).json()["items"] == []
    assert (await client.get("/api/listings/mine", headers=orgs["rest2"])).json() == []

    # Before acceptance, not even the parties see each other's phone or exact address.
    o = (await client.get(f"/api/orders/{oid}", headers=ngo)).json()
    assert (o["donor_contact"], o["recipient_contact"]) == (None, None)
    browse = (await client.get("/api/listings", headers=ngo)).json()["items"]
    assert "phones" not in json.dumps(browse) and "+880" not in json.dumps(browse)


async def test_export_and_delete_account(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)
    oid = await deliver(client, rest, ngo, lid, 5, 5)
    await client.post(f"/api/orders/{oid}/messages", json={"body": "ধন্যবাদ"}, headers=ngo)

    data = (await client.get("/api/auth/me/export", headers=ngo)).json()
    assert data["user"]["phone"] == "+8801733333333"
    assert data["org"]["name_bn"] == "আশার আলো"
    assert [m["body"] for m in data["order_messages"]] == ["ধন্যবাদ"]
    assert [o["id"] for o in data["orders_created"]] == [oid]

    assert (await client.delete("/api/auth/me", headers=ngo)).status_code == 204
    assert (await client.get("/api/auth/me", headers=ngo)).status_code == 401  # token dead now
    detail = (await client.get(f"/api/orders/{oid}", headers=rest)).json()
    # The org's business number stays with the order; the person's own phone is gone (export above).
    assert detail["recipient_contact"]["phones"] == ["+8801811111111"]
    assert detail["status"] == "completed"  # but the order history stays

    again = await login(client, "01733333333")  # the number can sign up afresh
    assert (await client.get("/api/orgs/me", headers=again)).json()["org"] is None


async def test_rate_limit_per_ip(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_chat(
        tools: Tools, msgs: list[dict[str, Any]], *_: object
    ) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "text", "text": "এক, "}
        yield {"type": "text", "text": "দুই"}

    monkeypatch.setattr("app.services.assistant.chat", fake_chat)
    h = await login(client, ADMIN)
    limiter = RateLimit(app, per_minute=3)
    transport = ASGITransport(app=limiter)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        # Streaming passes through untouched, and router endpoints count (not just /health).
        r = await c.post("/api/assistant/chat", json={"text": "হ্যালো"}, headers=h)
        events = [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")]
        assert [e["type"] for e in events] == ["text", "text", "done"]
        assert [(await c.get("/api/health")).status_code for _ in range(3)] == [200, 200, 429]
        r = await c.get("/api/impact")
        assert (r.status_code, r.json()) == (429, {"detail": "too_many_requests"})
        assert r.headers["retry-after"]
    limiter.window = -1  # next minute: counts reset
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        assert (await c.get("/api/health")).status_code == 200


async def test_rate_limit_ignores_forged_forwarded_for() -> None:
    limiter = RateLimit(app, per_minute=2)
    async with AsyncClient(transport=ASGITransport(app=limiter), base_url="http://test") as c:
        # Cloud Run appends the real client last; the caller controls everything left of it.
        codes = [
            (
                await c.get("/api/health", headers={"x-forwarded-for": f"10.0.0.{i}, 203.0.113.7"})
            ).status_code
            for i in range(3)
        ]
        assert codes == [200, 200, 429]
        other = {"x-forwarded-for": "203.0.113.8"}
        assert (await c.get("/api/health", headers=other)).status_code == 200
