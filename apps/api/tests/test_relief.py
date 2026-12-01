"""Relief zones: inside a zone, browse and need alerts reach twice as far, dry goods first."""

# ruff: noqa: F811  (orgs is a pytest fixture imported from test_listings)
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuditLog
from app.services.transport import KM_PER_DEG_LAT, ROAD_FACTOR
from tests.test_listings import meal, orgs  # noqa: F401
from tests.test_needs import need
from tests.test_orgs import NGO, RESTAURANT, login, review, signup

H = dict[str, str]


def north(road_km: float) -> float:
    """Latitude `road_km` (as the app measures it) due north of the NGO."""
    return float(NGO["lat"]) + road_km / ROAD_FACTOR / KM_PER_DEG_LAT  # type: ignore[arg-type]


async def far_restaurant(client: AsyncClient, admin: H, phone: str, lat: float) -> H:
    h = await login(client, phone)
    body = {**RESTAURANT, "name_bn": f"দূরের রেস্তোরাঁ {phone[-2:]}", "lat": lat}
    assert await review(client, admin, await signup(client, h, body), "approve") == 200
    return h


def zone(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "title_bn": "বন্যা ত্রাণ",
        "title_en": "Flood relief",
        "message_bn": "শুকনো খাবার আগে",
        "message_en": "Dry food first",
        "lat": NGO["lat"],
        "lng": NGO["lng"],
        "radius_km": 5,
        "ends_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
    }
    return {**body, **over}


async def add_zone(client: AsyncClient, admin: H, **over: object) -> str:
    r = await client.post("/api/admin/relief-zones", json=zone(**over), headers=admin)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def browse_ids(client: AsyncClient, h: H) -> list[str]:
    return [x["id"] for x in (await client.get("/api/listings", headers=h)).json()["items"]]


async def test_admin_only_and_audited(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    r = await client.post("/api/admin/relief-zones", json=zone(), headers=orgs["ngo"])
    assert r.status_code == 403
    r = await client.post(
        "/api/admin/relief-zones", json=zone(radius_km=500), headers=orgs["admin"]
    )
    assert r.status_code == 422
    zid = await add_zone(client, orgs["admin"])
    actions = (await db.scalars(select(AuditLog.action).where(AuditLog.entity_id == zid))).all()
    assert actions == ["relief.create"]
    r = await client.post(f"/api/admin/relief-zones/{zid}/end", headers=orgs["admin"])
    assert (r.status_code, r.json()["active"]) == (200, False)
    listed = (await client.get("/api/admin/relief-zones", headers=orgs["admin"])).json()
    assert [(z["id"], z["active"]) for z in listed] == [(zid, False)]
    actions = (await db.scalars(select(AuditLog.action).where(AuditLog.entity_id == zid))).all()
    assert sorted(actions) == ["relief.create", "relief.end"]


async def test_active_for_viewer(client: AsyncClient, orgs: dict[str, H]) -> None:
    url = "/api/relief-zones/active"
    zid = await add_zone(client, orgs["admin"])
    await add_zone(client, orgs["admin"], lat=24.5)  # far away: not the NGO's
    got = (await client.get(url, headers=orgs["ngo"])).json()
    assert [z["id"] for z in got] == [zid]
    await client.post(f"/api/admin/relief-zones/{zid}/end", headers=orgs["admin"])
    assert (await client.get(url, headers=orgs["ngo"])).json() == []
    no_org = await login(client, "01799999999")
    assert (await client.get(url, headers=no_org)).json() == []


async def test_browse_wider_and_ingredients_first(client: AsyncClient, orgs: dict[str, H]) -> None:
    admin, ngo = orgs["admin"], orgs["ngo"]
    radius = get_settings().browse_radius_km
    far = await far_restaurant(client, admin, "01766666666", north(1.5 * radius))
    far_id = (await client.post("/api/listings", json=meal(), headers=far)).json()["id"]
    assert far_id not in await browse_ids(client, ngo)

    # Same restaurant, so the same distance; the cooked meal's deadline is sooner.
    cooked = (await client.post("/api/listings", json=meal(), headers=orgs["rest"])).json()["id"]
    now = datetime.now(UTC)
    dry = meal(
        kind="ingredient",
        storage="sealed",
        cooked_at=None,
        unit="kg",
        quantity=20,
        expiry_date=(now + timedelta(days=30)).date().isoformat(),
        deadline=(now + timedelta(days=1)).isoformat(),
    )
    dry_id = (await client.post("/api/listings", json=dry, headers=orgs["rest"])).json()["id"]
    assert (await browse_ids(client, ngo))[:2] == [cooked, dry_id]

    await add_zone(client, admin)
    ids = await browse_ids(client, ngo)
    assert far_id in ids
    assert ids.index(dry_id) < ids.index(cooked)


async def test_overlapping_zones_double_once(client: AsyncClient, orgs: dict[str, H]) -> None:
    admin, ngo = orgs["admin"], orgs["ngo"]
    radius = get_settings().browse_radius_km
    near_far = await far_restaurant(client, admin, "01766666666", north(1.5 * radius))
    too_far = await far_restaurant(client, admin, "01777777777", north(2.5 * radius))
    a = (await client.post("/api/listings", json=meal(), headers=near_far)).json()["id"]
    b = (await client.post("/api/listings", json=meal(), headers=too_far)).json()["id"]
    await add_zone(client, admin)
    await add_zone(client, admin, radius_km=8)
    ids = await browse_ids(client, ngo)
    assert a in ids
    assert b not in ids  # x2 once; x4 would reach it


async def test_alert_needs_radius(client: AsyncClient, orgs: dict[str, H]) -> None:
    admin, ngo = orgs["admin"], orgs["ngo"]
    far = await far_restaurant(
        client, admin, "01766666666", north(1.5 * get_settings().match_radius_km)
    )
    r = await client.post("/api/needs", json=need(quantity=40), headers=ngo)
    assert r.status_code == 201, r.text

    async def matches() -> int:
        items = (await client.get("/api/notifications", headers=ngo)).json()["items"]
        return sum(n["type"] == "need_match" for n in items)

    await client.post("/api/listings", json=meal(price_per_unit=0), headers=far)
    assert await matches() == 0
    await add_zone(client, admin, radius_km=2)  # covers the NGO, not the restaurant
    await client.post("/api/listings", json=meal(price_per_unit=0), headers=far)
    assert await matches() == 1
