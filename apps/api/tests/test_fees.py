from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuditLog, Listing
from app.services.fees import csv_safe, fee_math
from app.services.safety_rules import DHAKA
from tests.test_listings import meal
from tests.test_orders import orgs, post_listing  # noqa: F401  (fixture)

H = dict[str, str]


def test_fee_math() -> None:
    assert fee_math(40, 0, Decimal(5)) == (0, 0)  # donations are never charged
    assert fee_math(17, 50, Decimal(5)) == (850, 43)  # billed on what arrived; 42.5 rounds up
    assert fee_math(1, 50, Decimal(3)) == (50, 2)  # 1.5 -> 2, whole taka
    assert fee_math(1, 50, Decimal("2.9")) == (50, 1)  # 1.45 -> 1
    assert fee_math(0.5, 25, Decimal(0)) == (13, 0)  # 12.5 -> 13; pilot fee is 0%


async def deliver(c: AsyncClient, donor: H, ngo: H, lid: str, qty: float, got: float) -> str:
    """Request, accept, agree transport, pick up and receive `got` of `qty`."""
    r = await c.post("/api/orders", json={"listing_id": lid, "qty": qty}, headers=ngo)
    oid = str(r.json()["id"])
    steps: list[tuple[str, H, object]] = [
        ("accept", donor, {"qty": qty}),
        ("transport", ngo, {"mode": "self", "cost": 0}),
        ("transport/accept", donor, {"version": 1}),
        ("ready", donor, None),
        ("picked-up", ngo, None),
        ("receive", ngo, {"qty_received": got, "condition": "ok"}),
    ]
    for step, h, body in steps:
        r = await c.post(f"/api/orders/{oid}/{step}", json=body, headers=h)
        assert r.status_code == 200, (step, r.text)
    return oid


async def test_ledger_invoices_and_impact(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "fee_pct", Decimal(5))
    rest, ngo, admin = orgs["rest"], orgs["ngo"], orgs["admin"]
    sale = await post_listing(client, rest)  # 40 portions at ৳50
    gift = await post_listing(client, rest, price_per_unit=0)

    await deliver(client, rest, ngo, sale, 20, 19)  # 19 >= 90%: completed, ৳950, fee 47.5 -> 48
    await deliver(client, rest, ngo, gift, 10, 10)  # donation: no ledger row
    short = await deliver(client, rest, ngo, sale, 20, 10)  # disputed: not billed yet
    assert (await client.get("/api/fees/invoices", headers=rest)).json()[0]["orders"] == 1

    url = f"/api/admin/orders/{short}/resolve"
    r = await client.post(url, json={"note": "দেখা হয়েছে", "billable_qty": 12}, headers=admin)
    assert r.json()["detail"] == "billable_above_received"
    r = await client.post(url, json={"note": "দেখা হয়েছে"}, headers=admin)  # bills the 10
    assert r.json()["status"] == "resolved"

    month = datetime.now(DHAKA).strftime("%Y-%m")
    [inv] = (await client.get("/api/fees/invoices", headers=rest)).json()
    assert (inv["month"], inv["orders"], inv["food_value"], inv["fee_amount"], inv["paid"]) == (
        month,
        2,
        1450,
        48 + 25,
        False,
    )
    assert (await client.get("/api/fees/invoices", headers=ngo)).json() == []

    r = await client.get(f"/api/fees/invoices/{month}/csv", headers=rest)
    assert r.headers["content-type"].startswith("text/csv")
    lines = r.text.lstrip("﻿").strip().splitlines()
    assert len(lines) == 3 and "চিকেন বিরিয়ানি" in lines[1] and "আশার আলো" in lines[1]
    r = await client.get(f"/api/fees/invoices/{month}/csv", headers=ngo)  # only its own rows
    assert len(r.text.strip().splitlines()) == 1
    assert (await client.get("/api/fees/invoices/2026-13/csv", headers=rest)).status_code == 422

    # Admin: month overview, CSV for any org, mark paid once.
    assert (await client.get(f"/api/admin/invoices?month={month}", headers=rest)).status_code == 403
    [row] = (await client.get(f"/api/admin/invoices?month={month}", headers=admin)).json()
    paid_url = f"/api/admin/invoices/{row['org_id']}/{month}/paid"
    r = await client.get(f"/api/admin/invoices/{row['org_id']}/{month}/csv", headers=admin)
    assert len(r.text.strip().splitlines()) == 3
    r = await client.post(paid_url, headers=admin)
    assert (r.json()["paid"], r.json()["fee_amount"]) == (True, 73)
    assert (await client.post(paid_url, headers=admin)).status_code == 404  # nothing left unpaid

    # Impact: 19 + 10 + 10 portions delivered, ৳1450 paid for 29 sold ones.
    imp = (await client.get("/api/impact")).json()  # public, no auth
    assert (imp["orders"], imp["meals"], imp["taka_paid"], imp["orgs"]) == (3, 39, 1450, 1)
    assert imp["taka_saved"] == 29 * (100 - 50) + 10 * 100
    assert imp["co2e_kg"] == round(39 * 0.4 * 2.5)
    assert (await client.get("/api/impact/me", headers=rest)).json()["meals"] == 39
    assert (await client.get("/api/impact/me", headers=orgs["ngo2"])).json()["orders"] == 0


async def test_pilot_metrics(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    rest, ngo, admin = orgs["rest"], orgs["ngo"], orgs["admin"]
    rest_id = (await client.get("/api/orgs/me", headers=rest)).json()["org"]["id"]
    other_id = (await client.get("/api/orgs/me", headers=orgs["rest2"])).json()["org"]["id"]

    body = meal()
    keys = ("kind", "title_bn", "quantity", "unit", "price_per_unit", "storage", "deadline")
    same = {k: body[k] for k in keys}
    logs = [
        AuditLog(action="ai.parse_listing", entity_id=org, detail={"draft": d})
        for org, d in ((rest_id, same), (rest_id, {**same, "quantity": 30}), (other_id, same))
    ]
    db.add_all(logs)
    await db.commit()
    r = await client.post("/api/listings", json={**body, "ai_parse_id": logs[2].id}, headers=rest)
    assert r.json()["detail"] == "invalid_ai_parse"  # another org's parse
    await post_listing(client, rest, **body, ai_parse_id=logs[0].id)  # published as drafted
    await post_listing(client, rest, **body, ai_parse_id=logs[1].id)  # changed 30 -> 40
    a = await post_listing(client, rest)  # manual

    for name in ("ngo", "ngo2"):  # two accepted orders that nobody picks up
        r = await client.post("/api/orders", json={"listing_id": a, "qty": 5}, headers=orgs[name])
        await client.post(f"/api/orders/{r.json()['id']}/accept", json={"qty": 5}, headers=rest)
    r = await client.post("/api/orders", json={"listing_id": a, "qty": 5}, headers=ngo)
    await client.post(f"/api/orders/{r.json()['id']}/accept", json={"qty": 5}, headers=rest)
    past = datetime.now(UTC) - timedelta(minutes=1)
    await db.execute(update(Listing).where(Listing.id == a).values(deadline=past))
    await db.commit()

    assert (await client.get("/api/admin/metrics", headers=rest)).status_code == 403
    m = (await client.get("/api/admin/metrics?days=7", headers=admin)).json()
    assert (m["listings_posted"], m["listings_claimed"], m["claim_rate"]) == (3, 1, 0.333)
    assert m["median_minutes_to_claim"] is not None
    assert (m["orders_accepted"], m["no_shows"], m["no_show_rate"]) == (3, 3, 1.0)
    assert (m["ai_drafts"], m["ai_edited"], m["ai_edit_rate"]) == (2, 1, 0.5)
    assert [(o["name_bn"], o["no_shows"]) for o in m["repeat_no_shows"]] == [("আশার আলো", 2)]


async def test_csv_neutralizes_formulas(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    title = '=HYPERLINK("http://evil.example","বিরিয়ানি")'
    lid = await post_listing(client, rest, title_bn=title)
    await deliver(client, rest, ngo, lid, 2, 2)
    month = datetime.now(DHAKA).strftime("%Y-%m")
    r = await client.get(f"/api/fees/invoices/{month}/csv", headers=rest)
    row = r.text.splitlines()[1]
    assert "'=HYPERLINK(" in row and ",=HYPERLINK(" not in row
    assert csv_safe("@SUM(A1)") == "'@SUM(A1)" and csv_safe(-5) == -5 and csv_safe("ভাত") == "ভাত"
