from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.qty import to_step, valid_qty
from tests.test_listings import meal
from tests.test_needs import need
from tests.test_orders import H, orgs  # noqa: F401  (fixture)


@pytest.mark.parametrize(
    ("unit", "qty", "ok"),
    [
        ("portion", "1", True),
        ("portion", "2.5", False),
        ("portion", "0", False),
        ("pcs", "100000", True),
        ("pack", "100001", False),
        ("kg", "0.5", True),
        ("kg", "1.5", True),
        ("kg", "0.3", False),
        ("kg", "-0.5", False),
    ],
)
def test_valid_qty(unit: str, qty: str, ok: bool) -> None:
    assert valid_qty(unit, Decimal(qty)) is ok


def test_to_step() -> None:
    assert to_step("kg", Decimal("2.7")) == Decimal("2.5")
    assert to_step("kg", Decimal("2.75")) == Decimal("3.0")
    assert to_step("portion", Decimal("2.7")) == 3


def rice(**over: object) -> dict[str, object]:
    now = datetime.now(UTC)
    return meal(
        kind="ingredient",
        storage="whole_produce",
        cooked_at=None,
        unit="kg",
        title_bn="চাল",
        deadline=(now + timedelta(hours=5)).isoformat(),
        **over,
    )


async def test_qty_steps_enforced_end_to_end(client: AsyncClient, orgs: dict[str, H]) -> None:  # noqa: F811
    rest, ngo = orgs["rest"], orgs["ngo"]
    r = await client.post("/api/listings", json=meal(quantity=2.5), headers=rest)
    assert (r.status_code, r.json()["detail"]) == (422, "qty_step_invalid")
    r = await client.post("/api/listings", json=rice(quantity=0.3), headers=rest)
    assert r.json()["detail"] == "qty_step_invalid"
    r = await client.post("/api/needs", json=need(quantity=2.5), headers=ngo)
    assert r.json()["detail"] == "qty_step_invalid"

    r = await client.post("/api/listings", json=rice(quantity=4.5), headers=rest)
    assert r.status_code == 201, r.text
    lid = r.json()["id"]

    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 0.3}, headers=ngo)
    assert r.json()["detail"] == "qty_step_invalid"
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 1.5}, headers=ngo)
    assert r.status_code == 201, r.text
    [x] = (await client.get("/api/listings", headers=ngo)).json()["items"]
    assert x["qty_remaining"] == 3.0  # 1.5 kg claimed from 4.5

    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 3}, headers=ngo)
    oid = r.json()["id"]
    r = await client.post(f"/api/orders/{oid}/accept", json={"qty": 2.2}, headers=rest)
    assert r.json()["detail"] == "qty_step_invalid"
    r = await client.post(f"/api/orders/{oid}/accept", json={"qty": 3}, headers=rest)
    assert r.json()["status"] == "accepted"
    await client.post(f"/api/orders/{oid}/transport", json={"mode": "self", "cost": 0}, headers=ngo)
    await client.post(f"/api/orders/{oid}/transport/accept", json={"version": 1}, headers=rest)
    await client.post(f"/api/orders/{oid}/ready", headers=rest)
    await client.post(f"/api/orders/{oid}/picked-up", headers=ngo)
    got = {"qty_received": 2.7, "condition": "ok"}
    r = await client.post(f"/api/orders/{oid}/receive", json=got, headers=ngo)
    assert r.json()["detail"] == "qty_step_invalid"
    # 90% of 3 kg is 2.7, rounded to the 0.5 kg step: 2.5 kg is not a shortfall.
    r = await client.post(
        f"/api/orders/{oid}/receive", json={**got, "qty_received": 2.5}, headers=ngo
    )
    assert (r.json()["status"], r.json()["qty_received"]) == ("completed", 2.5)
