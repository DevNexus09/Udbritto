"""Event announcements: a restaurant tells nearby recipients about a large offer ahead of time."""

# ruff: noqa: F811  (orgs is a pytest fixture imported from test_listings)
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from tests.test_listings import meal, orgs  # noqa: F401

H = dict[str, str]


def event(**over: object) -> dict[str, object]:
    when = datetime.now(UTC) + timedelta(days=1)
    body: dict[str, object] = {
        "occasion": "wedding",
        "title_bn": "বিয়ের অনুষ্ঠানের খাবার",
        "expected_at": when.isoformat(),
        "approx_portions": 200,
        "notes": "রাত ১১টার পর",
    }
    return {**body, **over}


async def announce(client: AsyncClient, h: H, **over: object) -> str:
    r = await client.post("/api/events", json=event(**over), headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def types(client: AsyncClient, h: H) -> list[str]:
    items = (await client.get("/api/notifications", headers=h)).json()["items"]
    return [n["type"] for n in items if n["type"].startswith("event_")]


async def mine(client: AsyncClient, h: H, eid: str) -> dict[str, object]:
    got = (await client.get("/api/events/mine", headers=h)).json()
    return dict(next(e for e in got if e["id"] == eid))


async def test_announce_window(client: AsyncClient, orgs: dict[str, H]) -> None:
    now = datetime.now(UTC)
    for delta, code in (
        (timedelta(hours=1), "event_too_soon"),
        (timedelta(days=15), "event_too_far"),
    ):
        r = await client.post(
            "/api/events",
            json=event(expected_at=(now + delta).isoformat()),
            headers=orgs["rest"],
        )
        assert (r.status_code, r.json()["detail"]) == (422, code)
    r = await client.post("/api/events", json=event(), headers=orgs["ngo"])
    assert r.json()["detail"] == "restaurant_only"
    eid = await announce(client, orgs["rest"])
    e = await mine(client, orgs["rest"], eid)
    assert (e["status"], e["interested"], e["listing_id"]) == ("announced", 0, None)


async def test_announce_notifies_recipients_only(client: AsyncClient, orgs: dict[str, H]) -> None:
    await announce(client, orgs["rest"])
    assert await types(client, orgs["ngo"]) == ["event_announced"]
    assert await types(client, orgs["rest2"]) == []
    notes = (await client.get("/api/notifications?lang=en", headers=orgs["ngo"])).json()["items"]
    n = next(n for n in notes if n["type"] == "event_announced")
    assert n["url"] == "/browse"
    assert "বিয়ের অনুষ্ঠানের খাবার" in n["body"]


async def test_interest_and_post(client: AsyncClient, orgs: dict[str, H]) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    eid = await announce(client, rest)
    up = (await client.get("/api/events/upcoming", headers=ngo)).json()
    assert [(e["id"], e["i_am_interested"]) for e in up] == [(eid, False)]
    assert (await client.post(f"/api/events/{eid}/interest", headers=ngo)).status_code == 204
    assert (
        await client.post(f"/api/events/{eid}/interest", headers=ngo)
    ).status_code == 204  # twice
    assert (await mine(client, rest, eid))["interested"] == 1
    up = (await client.get("/api/events/upcoming", headers=ngo)).json()
    assert up[0]["i_am_interested"] is True
    r = await client.post(f"/api/events/{eid}/interest", headers=orgs["rest2"])
    assert r.json()["detail"] == "recipients_only"

    r = await client.post("/api/listings", json=meal(event_id=eid), headers=orgs["rest2"])
    assert (r.status_code, r.json()["detail"]) == (409, "event_closed")  # not rest2's event
    r = await client.post("/api/listings", json=meal(event_id=eid), headers=rest)
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    e = await mine(client, rest, eid)
    assert (e["status"], e["listing_id"]) == ("posted", lid)
    assert await types(client, ngo) == ["event_posted", "event_announced"]

    r = await client.post("/api/listings", json=meal(event_id=eid), headers=rest)
    assert (r.status_code, r.json()["detail"]) == (409, "event_closed")
    r = await client.post(f"/api/events/{eid}/interest", headers=ngo)
    assert (r.status_code, r.json()["detail"]) == (409, "event_closed")
    assert (await client.get("/api/events/upcoming", headers=ngo)).json() == []

    assert (await client.post(f"/api/listings/{lid}/withdraw", headers=rest)).status_code == 200
    assert (await mine(client, rest, eid))["status"] == "posted"  # never postable twice


async def test_cancel_notifies_interested(client: AsyncClient, orgs: dict[str, H]) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    eid = await announce(client, rest)
    await client.post(f"/api/events/{eid}/interest", headers=ngo)
    assert (await client.delete(f"/api/events/{eid}/interest", headers=ngo)).status_code == 204
    assert (await mine(client, rest, eid))["interested"] == 0
    await client.post(f"/api/events/{eid}/interest", headers=ngo)

    r = await client.post(f"/api/events/{eid}/cancel", headers=orgs["rest2"])
    assert (r.status_code, r.json()["detail"]) == (404, "event_not_found")
    r = await client.post(f"/api/events/{eid}/cancel", headers=rest)
    assert (r.status_code, r.json()["status"]) == (200, "cancelled")
    assert await types(client, ngo) == ["event_cancelled", "event_announced"]
    r = await client.post(f"/api/events/{eid}/cancel", headers=rest)
    assert (r.status_code, r.json()["detail"]) == (409, "event_closed")


async def test_restaurant_cannot_list_upcoming(client: AsyncClient, orgs: dict[str, H]) -> None:
    r = await client.get("/api/events/upcoming", headers=orgs["rest"])
    assert (r.status_code, r.json()["detail"]) == (403, "recipients_only")
