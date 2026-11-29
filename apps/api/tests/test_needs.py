from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.services.transport import DEFAULT_RATES, blur, estimates, road_km
from tests.test_listings import meal
from tests.test_orgs import ADMIN, NGO, RESTAURANT, login, review, signup

FAR_NGO = {**NGO, "name_bn": "দূরের এনজিও", "lat": 24.05, "lng": 90.40}  # ~30 km north


def test_estimates() -> None:
    km = road_km(23.7808, 90.4152, 23.7808, 90.4152 + 0.01)  # ~1 km east, x1.4 road factor
    assert 1.4 < km < 1.5
    rickshaw = next(e for e in estimates(DEFAULT_RATES, 2.0) if e.mode == "rickshaw")
    assert (rickshaw.minutes, rickshaw.cost) == (15, 30 + 20 * 2 * 2)
    assert blur(23.78081) == blur(23.7812) == 23.781


def need(**over: object) -> dict[str, object]:
    now = datetime.now(UTC)
    body: dict[str, object] = {
        "category": "cooked_meal",
        "what": "৫০ জনের রাতের খাবার",
        "quantity": 50,
        "unit": "portion",
        "max_budget_total": 2000,
        "window_start": now.isoformat(),
        "window_end": (now + timedelta(hours=4)).isoformat(),
        "transport_modes": ["rickshaw", "cng"],
    }
    return {**body, **over}


@pytest.fixture
async def orgs(client: AsyncClient, sms: list[tuple[str, str]]) -> dict[str, dict[str, str]]:
    admin = await login(client, sms, ADMIN)
    out = {"admin": admin}
    for name, phone, body in (
        ("rest", "01722222222", {**RESTAURANT, "lng": 90.4252}),  # ~1.4 km road from the NGO
        ("ngo", "01733333333", NGO),
        ("far", "01744444444", FAR_NGO),
    ):
        h = await login(client, sms, phone)
        assert await review(client, admin, await signup(client, h, body), "approve") == 200
        out[name] = h
    return out


async def test_browse_distance_blur_and_radius(
    client: AsyncClient, sms: list[tuple[str, str]], orgs: dict[str, dict[str, str]]
) -> None:
    assert (
        await client.post("/api/listings", json=meal(), headers=orgs["rest"])
    ).status_code == 201

    [x] = (await client.get("/api/listings", headers=orgs["ngo"])).json()
    assert (x["lat"], x["lng"]) == (blur(RESTAURANT["lat"]), blur(90.4252))  # type: ignore[arg-type]
    assert 1.3 < x["distance_km"] < 1.6
    assert {e["mode"] for e in x["transport"]} == set(DEFAULT_RATES)

    assert (await client.get("/api/listings", headers=orgs["far"])).json() == []
    demo = await login(client, sms, "01755555555")  # no org: sees everything, no estimates
    [d] = (await client.get("/api/listings", headers=demo)).json()
    assert (d["distance_km"], d["transport"]) == (None, [])

    r = await client.patch(
        "/api/admin/transport-rates/van",
        json={"base": 500, "per_km": 0, "kmh": 10},
        headers=orgs["admin"],
    )
    assert r.status_code == 200
    [x] = (await client.get("/api/listings", headers=orgs["ngo"])).json()
    assert next(e for e in x["transport"] if e["mode"] == "van")["cost"] == 500
    r = await client.patch("/api/admin/transport-rates/van", json=r.json(), headers=orgs["rest"])
    assert r.status_code == 403


async def test_needs_flow(
    client: AsyncClient, sms: list[tuple[str, str]], orgs: dict[str, dict[str, str]]
) -> None:
    r = await client.post("/api/needs", json=need(), headers=orgs["ngo"])
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    assert r.json()["state"] == "open"
    assert (await client.post("/api/needs", json=need(), headers=orgs["far"])).status_code == 201

    [n] = (await client.get("/api/needs/near", headers=orgs["rest"])).json()
    assert (n["id"], n["org_name_bn"]) == (nid, NGO["name_bn"])
    assert (await client.get("/api/needs/near", headers=orgs["ngo"])).json()["detail"] == (
        "restaurant_only"
    )

    r = await client.post(f"/api/needs/{nid}/close", headers=orgs["rest"])
    assert r.status_code == 404  # not theirs
    r = await client.post(f"/api/needs/{nid}/close", headers=orgs["ngo"])
    assert r.json()["state"] == "closed"
    assert (await client.get("/api/needs/near", headers=orgs["rest"])).json() == []
    mine = (await client.get("/api/needs/mine", headers=orgs["ngo"])).json()
    assert [m["state"] for m in mine] == ["closed"]


async def test_need_validation(
    client: AsyncClient, sms: list[tuple[str, str]], orgs: dict[str, dict[str, str]]
) -> None:
    now = datetime.now(UTC)
    r = await client.post("/api/needs", json=need(), headers=orgs["rest"])
    assert r.json()["detail"] == "restaurant_ingredients_only"
    ok = need(category="ingredient", unit="kg")
    assert (await client.post("/api/needs", json=ok, headers=orgs["rest"])).status_code == 201

    flipped = need(window_end=(now - timedelta(hours=1)).isoformat())
    r = await client.post("/api/needs", json=flipped, headers=orgs["ngo"])
    assert r.json()["detail"] == "window_invalid"
    past = need(
        window_start=(now - timedelta(hours=2)).isoformat(),
        window_end=(now - timedelta(hours=1)).isoformat(),
    )
    assert (await client.post("/api/needs", json=past, headers=orgs["ngo"])).json()["detail"] == (
        "window_past"
    )
    r = await client.post("/api/needs", json=need(transport_modes=[]), headers=orgs["ngo"])
    assert r.status_code == 422

    pending = await login(client, sms, "01766666666")
    await signup(client, pending, NGO)
    r = await client.post("/api/needs", json=need(), headers=pending)
    assert r.json()["detail"] == "org_not_verified"
