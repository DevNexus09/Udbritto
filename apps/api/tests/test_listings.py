from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing
from app.routers.listings import feeds
from app.services.safety_rules import DEFAULT_HOURS, DHAKA, SafetyError, deadline_cap
from tests.test_orgs import ADMIN, NGO, RESTAURANT, login, review, signup

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("kind", "storage", "cap"),
    [
        ("cooked_meal", "hot_held", NOW + timedelta(hours=3)),  # cooked 1 h ago, 4 h cap
        ("cooked_meal", "ambient_cooked", NOW + timedelta(hours=1)),
        ("cooked_meal", "chilled", NOW + timedelta(hours=23)),
        ("ingredient", "sealed", datetime(2026, 12, 5, 23, 59, 59, tzinfo=DHAKA)),
        ("ingredient", "whole_produce", NOW + timedelta(hours=72)),
    ],
)
def test_cap_per_storage(kind: str, storage: str, cap: datetime) -> None:
    got = deadline_cap(
        DEFAULT_HOURS, kind, storage, NOW - timedelta(hours=1), date(2026, 12, 5), NOW
    )
    assert got == cap


@pytest.mark.parametrize(
    ("kind", "storage", "cooked_at", "expiry", "code"),
    [
        ("cooked_meal", "hot_held", None, None, "cooked_at_required"),
        ("cooked_meal", "chilled", NOW + timedelta(hours=1), None, "cooked_at_future"),
        ("ingredient", "sealed", None, None, "expiry_date_required"),
        ("cooked_meal", "sealed", None, date(2026, 12, 5), "storage_kind_mismatch"),
        ("ingredient", "hot_held", NOW, None, "storage_kind_mismatch"),
    ],
)
def test_cap_rejects(
    kind: str, storage: str, cooked_at: datetime | None, expiry: date | None, code: str
) -> None:
    with pytest.raises(SafetyError) as e:
        deadline_cap(DEFAULT_HOURS, kind, storage, cooked_at, expiry, NOW)
    assert e.value.code == code


def meal(**over: object) -> dict[str, object]:
    now = datetime.now(UTC)
    body: dict[str, object] = {
        "kind": "cooked_meal",
        "title_bn": "চিকেন বিরিয়ানি",
        "quantity": 40,
        "unit": "portion",
        "price_per_unit": 50,
        "storage": "hot_held",
        "cooked_at": (now - timedelta(hours=1)).isoformat(),
        "allergens": ["dairy"],
        "pickup_from": now.isoformat(),
        "deadline": (now + timedelta(hours=2)).isoformat(),
        "hygiene_ok": True,
    }
    return {**body, **over}


@pytest.fixture
async def orgs(client: AsyncClient) -> dict[str, dict[str, str]]:
    admin = await login(client, ADMIN)
    rest = await login(client, "01722222222")
    ngo = await login(client, "01733333333")
    rest2 = await login(client, "01744444444")
    for h, body in ((rest, RESTAURANT), (ngo, NGO), (rest2, RESTAURANT)):
        assert await review(client, admin, await signup(client, h, body), "approve") == 200
    return {"admin": admin, "rest": rest, "ngo": ngo, "rest2": rest2}


def test_feeds() -> None:
    assert feeds(Listing(kind="cooked_meal", unit="portion", qty_remaining=Decimal(40)), 0.4) == 40
    assert feeds(Listing(kind="cooked_meal", unit="kg", qty_remaining=Decimal("12.5")), 0.4) == 31
    assert feeds(Listing(kind="ingredient", unit="kg", qty_remaining=Decimal(10)), 0.4) is None
    assert feeds(Listing(kind="cooked_meal", unit="pack", qty_remaining=Decimal(5)), 0.4) is None


async def test_feeds_in_api(client: AsyncClient, orgs: dict[str, dict[str, str]]) -> None:
    assert (
        await client.post("/api/listings", json=meal(), headers=orgs["rest"])
    ).status_code == 201
    mine = (await client.get("/api/listings/mine", headers=orgs["rest"])).json()
    assert mine[0]["feeds"] == 40


async def test_mine_interest_counts(client: AsyncClient, orgs: dict[str, dict[str, str]]) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = (await client.post("/api/listings", json=meal(), headers=rest)).json()["id"]
    now = datetime.now(UTC)
    need = {
        "category": "cooked_meal",
        "what": "৫০ জনের রাতের খাবার",
        "quantity": 50,
        "unit": "portion",
        "max_budget_total": 2000,
        "window_start": now.isoformat(),
        "window_end": (now + timedelta(hours=4)).isoformat(),
        "transport_modes": ["rickshaw"],
    }
    assert (await client.post("/api/needs", json=need, headers=ngo)).status_code == 201
    # Same place, other unit: not counted.
    other = {**need, "unit": "kg", "quantity": 10}
    assert (await client.post("/api/needs", json=other, headers=ngo)).status_code == 201
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 5}, headers=ngo)
    assert r.status_code == 201, r.text
    oid = r.json()["id"]

    mine = (await client.get("/api/listings/mine", headers=rest)).json()
    assert (mine[0]["open_requests"], mine[0]["nearby_needs"]) == (1, 1)

    r = await client.post(f"/api/orders/{oid}/decline", json={}, headers=rest)
    assert r.json()["status"] == "declined"
    mine = (await client.get("/api/listings/mine", headers=rest)).json()
    assert (mine[0]["open_requests"], mine[0]["nearby_needs"]) == (0, 1)


async def test_cap_enforced_by_api(client: AsyncClient, orgs: dict[str, dict[str, str]]) -> None:
    h = orgs["rest"]
    now = datetime.now(UTC)
    late = meal(deadline=(now + timedelta(hours=3, minutes=1)).isoformat())  # cooked 1 h ago
    r = await client.post("/api/listings", json=late, headers=h)
    assert (r.status_code, r.json()["detail"]) == (422, "deadline_past_cap")

    r = await client.post("/api/listings", json=meal(cooked_at=None), headers=h)
    assert r.json()["detail"] == "cooked_at_required"
    r = await client.post("/api/listings", json=meal(hygiene_ok=False), headers=h)
    assert r.status_code == 422
    bad_photo = meal(photos=["listings/someone-else/x.jpg"])
    r = await client.post("/api/listings", json=bad_photo, headers=h)
    assert r.json()["detail"] == "invalid_photo"

    sealed = meal(
        kind="ingredient",
        storage="sealed",
        cooked_at=None,
        expiry_date=(now + timedelta(days=2)).date().isoformat(),
        deadline=(now + timedelta(days=1)).isoformat(),
        unit="pack",
    )
    assert (await client.post("/api/listings", json=sealed, headers=h)).status_code == 201


async def test_admin_edits_rule(client: AsyncClient, orgs: dict[str, dict[str, str]]) -> None:
    r = await client.patch(
        "/api/admin/safety-rules/hot_held", json={"max_hours": 2}, headers=orgs["admin"]
    )
    assert r.status_code == 200
    r = await client.get("/api/listings/rules", headers=orgs["ngo"])
    assert {x["storage"]: x["max_hours"] for x in r.json()}["hot_held"] == 2
    # deadline 2 h out, cooked 1 h ago: now over the 2 h cap
    r = await client.post("/api/listings", json=meal(), headers=orgs["rest"])
    assert r.json()["detail"] == "deadline_past_cap"
    r = await client.patch(
        "/api/admin/safety-rules/hot_held", json={"max_hours": 9}, headers=orgs["rest"]
    )
    assert r.status_code == 403


async def test_only_approved_restaurants_post(
    client: AsyncClient, orgs: dict[str, dict[str, str]]
) -> None:
    r = await client.post("/api/listings", json=meal(), headers=orgs["ngo"])
    assert r.json()["detail"] == "restaurant_only"
    pending = await login(client, "01755555555")
    await signup(client, pending, RESTAURANT)
    r = await client.post("/api/listings", json=meal(), headers=pending)
    assert r.json()["detail"] == "org_not_verified"


async def test_browse_hides_expired_and_ineligible(
    client: AsyncClient, orgs: dict[str, dict[str, str]], db: AsyncSession
) -> None:
    r = await client.post("/api/listings", json=meal(), headers=orgs["rest"])
    assert r.status_code == 201, r.text
    lid = r.json()["id"]

    browse = (await client.get("/api/listings", headers=orgs["ngo"])).json()["items"]
    assert [x["id"] for x in browse] == [lid]
    assert browse[0]["org_name_bn"] == RESTAURANT["name_bn"]
    # cooked meals are for NGOs/kitchens only
    assert (await client.get("/api/listings", headers=orgs["rest2"])).json()["items"] == []

    past = datetime.now(UTC) - timedelta(minutes=1)
    await db.execute(update(Listing).where(Listing.id == lid).values(deadline=past))
    await db.commit()
    assert (await client.get("/api/listings", headers=orgs["ngo"])).json()["items"] == []
    mine = (await client.get("/api/listings/mine", headers=orgs["rest"])).json()
    assert mine[0]["state"] == "expired"
    r = await client.post(f"/api/listings/{lid}/withdraw", headers=orgs["rest"])
    assert r.json()["detail"] == "not_editable"


async def test_edit_and_withdraw(
    client: AsyncClient, orgs: dict[str, dict[str, str]], db: AsyncSession
) -> None:
    lid = (await client.post("/api/listings", json=meal(), headers=orgs["rest"])).json()["id"]

    r = await client.put(f"/api/listings/{lid}", json=meal(quantity=30), headers=orgs["rest2"])
    assert r.status_code == 404  # another restaurant's listing

    # 10 already claimed (Phase 5 will do this through orders)
    await db.execute(update(Listing).where(Listing.id == lid).values(qty_remaining=30))
    await db.commit()
    r = await client.put(f"/api/listings/{lid}", json=meal(quantity=25), headers=orgs["rest"])
    assert r.status_code == 200, r.text
    assert (r.json()["quantity"], r.json()["qty_remaining"]) == (25, 15)
    r = await client.put(f"/api/listings/{lid}", json=meal(quantity=5), headers=orgs["rest"])
    assert r.json()["detail"] == "quantity_below_claimed"

    r = await client.post(f"/api/listings/{lid}/withdraw", headers=orgs["rest"])
    assert r.json()["state"] == "withdrawn"
    assert (await client.get("/api/listings", headers=orgs["ngo"])).json()["items"] == []
