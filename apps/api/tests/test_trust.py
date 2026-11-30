"""PLAN Phase 6: ratings & trust (T1–T4) and the pickup handover code (R8)."""

# ruff: noqa: F811  (orgs is a pytest fixture imported from test_orders)
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing, OrderEvent, Org
from app.services.trust import score
from tests.test_order_lifecycle import _jobs, order, run_lifecycle, step  # noqa: F401
from tests.test_orders import H, orgs, post_listing  # noqa: F401


async def ready_order(client: AsyncClient, rest: H, ngo: H, lid: str, qty: int = 5) -> str:
    oid = await order(client, ngo, lid, qty)
    await step(client, rest, oid, "accept", {"qty": qty})
    await step(client, ngo, oid, "transport", {"mode": "self", "cost": 0})
    await step(client, rest, oid, "transport/accept", {"version": 1})
    await step(client, rest, oid, "ready")
    return oid


async def completed_order(client: AsyncClient, rest: H, ngo: H, lid: str) -> str:
    oid = await ready_order(client, rest, ngo, lid)
    await step(client, ngo, oid, "picked-up")
    await step(client, ngo, oid, "receive", {"qty_received": 5, "condition": "ok"})
    return oid


def test_score_formula() -> None:
    assert score(0, 0, None) == Decimal("4.00")  # no data: the prior
    assert score(25, 5, 1.0) == Decimal("4.50")  # five 5-stars: (20 + 25) / 10
    assert score(25, 5, 0.5) == Decimal("2.25")  # halved by a 50% completion rate


async def test_handover_code(client: AsyncClient, orgs: dict[str, H]) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    oid = await ready_order(client, rest, ngo, await post_listing(client, rest))
    code = (await client.get(f"/api/orders/{oid}", headers=ngo)).json()["handover_code"]
    assert len(code) == 4 and code.isdigit()
    assert (await client.get("/api/orders", headers=rest)).json()[0]["handover_code"] is None

    wrong = f"{(int(code) + 1) % 10_000:04d}"
    url = f"/api/orders/{oid}/picked-up"
    assert (await client.post(url, headers=rest)).json()["detail"] == "handover_code_invalid"
    r = await client.post(url, json={"code": "১২৩৪"}, headers=rest)  # no 500 on non-ASCII
    assert r.json()["detail"] == "handover_code_invalid"
    for _ in range(3):
        r = await client.post(url, json={"code": wrong}, headers=rest)
        assert (r.status_code, r.json()["detail"]) == (400, "handover_code_invalid")
    r = await client.post(url, json={"code": code}, headers=rest)  # 5 misses: locked
    assert (r.status_code, r.json()["detail"]) == (423, "handover_locked")
    await step(client, ngo, oid, "picked-up")  # the recipient can still confirm


async def test_ratings_once_per_side_within_window(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)
    early = await ready_order(client, rest, ngo, lid)
    r = await client.post(f"/api/orders/{early}/rating", json={"stars": 5}, headers=ngo)
    assert r.json()["detail"] == "invalid_transition"

    oid = await completed_order(client, rest, ngo, lid)
    got = (await client.get(f"/api/orders/{oid}", headers=ngo)).json()
    assert (got["can_rate"], got["my_rating"]) == (True, None)
    for h in (rest, ngo):  # both sides were asked
        types = [
            n["type"] for n in (await client.get("/api/notifications", headers=h)).json()["items"]
        ]
        assert "rating_request" in types

    url = f"/api/orders/{oid}/rating"
    bad = {"stars": 4, "tags": ["polite"]}  # a donor tag, not a recipient's
    assert (await client.post(url, json=bad, headers=ngo)).json()["detail"] == "invalid_tag"
    body = {"stars": 4, "tags": ["as_described", "on_time"], "comment": "ভালো"}
    r = await client.post(url, json=body, headers=ngo)
    assert r.status_code == 201, r.text
    assert (r.json()["my_rating"], r.json()["can_rate"]) == (4, False)
    assert (await client.post(url, json=body, headers=ngo)).json()["detail"] == "already_rated"
    assert (await client.post(url, json={"stars": 2}, headers=orgs["ngo2"])).status_code == 404

    rest_org = (await client.get("/api/orgs/me", headers=rest)).json()["org"]
    assert (rest_org["ratings_count"], rest_org["trust_score"]) == (1, 4.0)  # (20+4)/6
    public = (await client.get(f"/api/orgs/{rest_org['id']}/trust", headers=ngo)).json()
    assert public["comments"] is None and public["top_tags"] == ["as_described", "on_time"]
    own = (await client.get(f"/api/orgs/{rest_org['id']}/trust", headers=rest)).json()
    assert [c["comment"] for c in own["comments"]] == ["ভালো"]

    # The donor's window closes 7 days after completion.
    await db.execute(
        update(OrderEvent)
        .where(OrderEvent.order_id == oid)
        .values(at=datetime.now(UTC) - timedelta(days=8))
    )
    await db.commit()
    r = await client.post(url, json={"stars": 5}, headers=rest)
    assert r.json()["detail"] == "rating_window_closed"


async def test_three_no_shows_block_requests_until_admin_clears(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest, ngo, admin = orgs["rest"], orgs["ngo"], orgs["admin"]
    lid = await post_listing(client, rest)
    for _ in range(3):
        oid = await order(client, ngo, lid)
        await step(client, rest, oid, "accept", {"qty": 5})
    await db.execute(update(Listing).values(deadline=datetime.now(UTC) - timedelta(minutes=61)))
    await db.commit()
    assert (await run_lifecycle(client))["no_show"] == 3

    me = (await client.get("/api/orgs/me", headers=ngo)).json()["org"]
    assert me["request_blocked_until"] is not None
    fresh = await post_listing(client, rest)
    r = await client.post("/api/orders", json={"listing_id": fresh, "qty": 1}, headers=ngo)
    assert (r.status_code, r.json()["detail"]) == (403, "requests_blocked")

    r = await client.post(f"/api/admin/orgs/{me['id']}/unblock", headers=admin)
    assert r.status_code == 200 and r.json()["request_blocked_until"] is None
    # The nightly recompute leaves an admin's clear alone.
    r = await client.post("/api/internal/jobs/trust-scores", headers={"X-Job-Secret": "s" * 32})
    assert r.status_code == 200, r.text
    org = await db.get(Org, me["id"], populate_existing=True)
    assert org is not None and org.request_blocked_until is None and org.no_show_count_30d == 3
    await order(client, ngo, fresh, 1)
