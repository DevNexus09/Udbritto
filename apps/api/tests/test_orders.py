import asyncio
from decimal import Decimal

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Listing
from tests.test_listings import meal
from tests.test_orgs import ADMIN, NGO, RESTAURANT, login, review, signup

H = dict[str, str]


@pytest.fixture
async def orgs(client: AsyncClient) -> dict[str, H]:
    admin = await login(client, ADMIN)
    out = {"admin": admin}
    for name, phone, body in (
        ("rest", "01722222222", RESTAURANT),
        ("ngo", "01733333333", NGO),
        ("ngo2", "01744444444", {**NGO, "name_bn": "দ্বিতীয় এনজিও"}),
        ("rest2", "01755555555", {**RESTAURANT, "name_bn": "অন্য রেস্তোরাঁ"}),
    ):
        h = await login(client, phone)
        assert await review(client, admin, await signup(client, h, body), "approve") == 200
        out[name] = h
    return out


async def post_listing(client: AsyncClient, h: H, **over: object) -> str:
    r = await client.post("/api/listings", json=meal(**over), headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def remaining(db: AsyncSession, lid: str) -> Decimal:
    listing = await db.get(Listing, lid, populate_existing=True)
    assert listing is not None
    return listing.qty_remaining


async def test_full_flow_ends_in_dispute(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_confirm(bucket: str, key: str, max_bytes: int, types: set[str]) -> None:
        if key.endswith("never-uploaded.jpg"):
            raise HTTPException(400, "upload_invalid")

    monkeypatch.setattr("app.routers.orders.confirm", fake_confirm)
    rest, ngo, admin = orgs["rest"], orgs["ngo"], orgs["admin"]
    lid = await post_listing(client, rest)  # 40 portions

    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 30}, headers=ngo)
    assert r.status_code == 201, r.text
    oid, o = r.json()["id"], r.json()
    assert (o["status"], o["unit_price"], o["donor_contact"]) == ("requested", 50, None)
    assert await remaining(db, lid) == 10

    # Outsiders can't see or touch it.
    assert (await client.get(f"/api/orders/{oid}", headers=orgs["ngo2"])).status_code == 404
    r = await client.post(f"/api/orders/{oid}/accept", json={"qty": 20}, headers=ngo)
    assert r.json()["detail"] == "wrong_side"

    r = await client.post(f"/api/orders/{oid}/accept", json={"qty": 20}, headers=rest)
    o = r.json()
    assert (o["status"], o["qty_accepted"]) == ("accepted", 20)
    assert o["donor_contact"]["address"] == RESTAURANT["address"]
    # The org's contact numbers, never members' personal phones.
    assert o["donor_contact"]["phones"] == ["+8801822222222", "+8801822222223"]
    assert await remaining(db, lid) == 20  # partial accept gave 10 back

    r = await client.post(f"/api/orders/{oid}/ready", headers=rest)
    assert r.json()["detail"] == "invalid_transition"  # no transport agreed yet
    proposal = {"mode": "rider", "cost": 150, "rider_name": "করিম", "rider_phone": "01799999999"}
    r = await client.post(f"/api/orders/{oid}/transport", json=proposal, headers=ngo)
    assert r.json()["rider_phone"] == "+8801799999999"
    r = await client.post(f"/api/orders/{oid}/transport/accept", json={"version": 1}, headers=ngo)
    assert r.json()["detail"] == "own_proposal"
    r = await client.post(f"/api/orders/{oid}/transport/accept", json={"version": 1}, headers=rest)
    assert (r.json()["status"], r.json()["transport_cost"]) == ("transport_agreed", 150)

    assert (await client.post(f"/api/orders/{oid}/ready", headers=ngo)).status_code == 403
    assert (await client.post(f"/api/orders/{oid}/ready", headers=rest)).status_code == 200
    assert (await client.post(f"/api/orders/{oid}/picked-up", headers=ngo)).status_code == 200
    r = await client.post(f"/api/orders/{oid}/cancel", json={"reason": "late"}, headers=rest)
    assert r.json()["detail"] == "invalid_transition"  # too late to cancel after pickup

    r = await client.post(
        f"/api/orders/{oid}/photo", json={"content_type": "image/jpeg", "size": 90_000}, headers=ngo
    )
    key = r.json()["key"]
    assert key.startswith(f"orders/{oid}/")
    bad = {"qty_received": 17, "condition": "ok", "photo": "orders/other/x.jpg"}
    r = await client.post(f"/api/orders/{oid}/receive", json=bad, headers=ngo)
    assert r.json()["detail"] == "invalid_photo"
    missing = {**bad, "photo": f"orders/{oid}/never-uploaded.jpg"}
    r = await client.post(f"/api/orders/{oid}/receive", json=missing, headers=ngo)
    assert (r.status_code, r.json()["detail"]) == (400, "upload_invalid")
    got = {"qty_received": 17, "condition": "ok", "photo": key}  # 17 < 90% of 20
    r = await client.post(f"/api/orders/{oid}/receive", json=got, headers=ngo)
    assert r.json()["status"] == "disputed"
    assert r.json()["receipt_photo_url"]

    disputes = (await client.get("/api/admin/orders", headers=admin)).json()["items"]
    assert [d["id"] for d in disputes] == [oid]
    assert (await client.get(f"/api/orders/{oid}", headers=admin)).json()["side"] == "admin"
    r = await client.post(f"/api/admin/orders/{oid}/resolve", json={"note": "x"}, headers=rest)
    assert r.status_code == 403
    r = await client.post(
        f"/api/admin/orders/{oid}/resolve", json={"note": "১৭ প্লেটের দাম"}, headers=admin
    )
    assert r.json()["status"] == "resolved"

    o = (await client.get(f"/api/orders/{oid}", headers=ngo)).json()
    assert (o["donor_contact"], o["recipient_contact"]) == (None, None)  # closed: no phones/pins
    assert [(e["actor_kind"], e["from_status"], e["to_status"]) for e in o["events"]] == [
        ("recipient", None, "requested"),
        ("donor", "requested", "accepted"),
        ("donor", "accepted", "transport_agreed"),
        ("donor", "transport_agreed", "ready_for_pickup"),
        ("recipient", "ready_for_pickup", "picked_up"),
        ("recipient", "picked_up", "disputed"),
        ("admin", "disputed", "resolved"),
    ]
    assert o["events"][1]["data"] == {"qty": "20"}


async def test_concurrent_claims_never_oversell(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    lid = await post_listing(client, orgs["rest"], quantity=5)
    rs = await asyncio.gather(
        *(
            client.post("/api/orders", json={"listing_id": lid, "qty": 4}, headers=orgs[n])
            for n in ("ngo", "ngo2")
        )
    )
    assert sorted(r.status_code for r in rs) == [201, 409]
    assert await remaining(db, lid) == 1
    state = (await client.get("/api/listings/mine", headers=orgs["rest"])).json()[0]["state"]
    assert state == "active"


async def test_rules_and_releases(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest, quantity=10)

    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 1}, headers=rest)
    assert r.json()["detail"] == "own_listing"
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 1}, headers=orgs["rest2"])
    assert r.json()["detail"] == "not_eligible"  # cooked meals: NGOs/kitchens only
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 11}, headers=ngo)
    assert r.json()["detail"] == "not_enough_left"

    a = (await client.post("/api/orders", json={"listing_id": lid, "qty": 10}, headers=ngo)).json()
    mine = (await client.get("/api/listings/mine", headers=rest)).json()
    assert mine[0]["state"] == "fully_claimed"
    r = await client.post(f"/api/orders/{a['id']}/cancel", json={"reason": "no"}, headers=rest)
    assert r.json()["detail"] == "wrong_side"  # donors decline fresh requests
    r = await client.post(f"/api/orders/{a['id']}/decline", json={}, headers=rest)
    assert r.json()["status"] == "declined"
    assert await remaining(db, lid) == 10

    b = (await client.post("/api/orders", json={"listing_id": lid, "qty": 6}, headers=ngo)).json()
    await client.post(f"/api/orders/{b['id']}/accept", json={"qty": 6}, headers=rest)
    r = await client.post(f"/api/orders/{b['id']}/cancel", json={"reason": "গাড়ি নেই"}, headers=ngo)
    assert (r.json()["status"], r.json()["cancel_reason"]) == ("cancelled", "গাড়ি নেই")
    assert await remaining(db, lid) == 10

    listed = (await client.get("/api/orders", headers=rest)).json()
    assert {(x["id"], x["side"]) for x in listed} == {(a["id"], "donor"), (b["id"], "donor")}


async def test_messages_and_clean_completion(client: AsyncClient, orgs: dict[str, H]) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)
    oid = (
        await client.post("/api/orders", json={"listing_id": lid, "qty": 10}, headers=ngo)
    ).json()["id"]
    r = await client.post(f"/api/orders/{oid}/messages", json={"body": "কখন আসব?"}, headers=ngo)
    first = r.json()["id"]
    await client.post(f"/api/orders/{oid}/messages", json={"body": "৮টায়"}, headers=rest)
    msgs = (await client.get(f"/api/orders/{oid}/messages", headers=rest)).json()
    assert [(m["side"], m["body"]) for m in msgs] == [("recipient", "কখন আসব?"), ("donor", "৮টায়")]
    newer = (await client.get(f"/api/orders/{oid}/messages?after={first}", headers=ngo)).json()
    assert [m["body"] for m in newer] == ["৮টায়"]
    r = await client.get(f"/api/orders/{oid}/messages", headers=orgs["ngo2"])
    assert r.status_code == 404

    await client.post(f"/api/orders/{oid}/accept", json={"qty": 10}, headers=rest)
    await client.post(
        f"/api/orders/{oid}/transport", json={"mode": "self", "cost": 0}, headers=rest
    )
    await client.post(f"/api/orders/{oid}/transport/accept", json={"version": 1}, headers=ngo)
    await client.post(f"/api/orders/{oid}/ready", headers=rest)
    code = (await client.get(f"/api/orders/{oid}", headers=ngo)).json()["handover_code"]
    assert (await client.get(f"/api/orders/{oid}", headers=rest)).json()["handover_code"] is None
    r = await client.post(f"/api/orders/{oid}/picked-up", json={"code": code}, headers=rest)
    assert r.status_code == 200, r.text
    ok = {"qty_received": 9, "condition": "concerns"}  # 90%: no dispute
    r = await client.post(f"/api/orders/{oid}/receive", json=ok, headers=ngo)
    assert r.json()["status"] == "completed"
    unsafe = await post_listing(client, rest)
    # unsafe is always a dispute, whatever the quantity
    o2 = (
        await client.post("/api/orders", json={"listing_id": unsafe, "qty": 2}, headers=ngo)
    ).json()
    await client.post(f"/api/orders/{o2['id']}/accept", json={"qty": 2}, headers=rest)
    await client.post(
        f"/api/orders/{o2['id']}/transport", json={"mode": "self", "cost": 0}, headers=ngo
    )
    await client.post(f"/api/orders/{o2['id']}/transport/accept", json={"version": 1}, headers=rest)
    await client.post(f"/api/orders/{o2['id']}/ready", headers=rest)
    await client.post(f"/api/orders/{o2['id']}/picked-up", headers=ngo)
    bad = {"qty_received": 2, "condition": "unsafe"}
    r = await client.post(f"/api/orders/{o2['id']}/receive", json=bad, headers=ngo)
    assert r.json()["status"] == "disputed"


async def test_accepting_a_stale_transport_proposal(
    client: AsyncClient, orgs: dict[str, H]
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=ngo)
    oid = r.json()["id"]
    await client.post(f"/api/orders/{oid}/accept", json={"qty": 2}, headers=rest)
    url = f"/api/orders/{oid}/transport"
    r = await client.post(url, json={"mode": "rider", "cost": 100}, headers=rest)
    assert r.json()["transport_version"] == 1
    r = await client.post(url, json={"mode": "rider", "cost": 300}, headers=rest)  # raised price
    assert r.json()["transport_version"] == 2
    r = await client.post(f"{url}/accept", json={"version": 1}, headers=ngo)
    assert (r.status_code, r.json()["detail"]) == (409, "proposal_changed")
    r = await client.post(f"{url}/accept", json={"version": 2}, headers=ngo)
    assert (r.json()["status"], r.json()["transport_cost"]) == ("transport_agreed", 300)


async def test_crossed_group_orders_never_deadlock(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    a = await post_listing(client, orgs["rest"], quantity=5)
    b = await post_listing(client, orgs["rest"], quantity=5)
    for _ in range(5):  # the race is timing-dependent; a few rounds make a deadlock likely
        rs = await asyncio.gather(
            client.post(
                "/api/orders/group",
                json={"items": [{"listing_id": a, "qty": 1}, {"listing_id": b, "qty": 1}]},
                headers=orgs["ngo"],
            ),
            client.post(
                "/api/orders/group",
                json={"items": [{"listing_id": b, "qty": 1}, {"listing_id": a, "qty": 1}]},
                headers=orgs["ngo2"],
            ),
        )
        assert all(r.status_code in (201, 409) for r in rs), [r.text for r in rs]
        if rs[1].status_code == 201:  # response keeps the request's order, not the lock order
            assert [o["listing_id"] for o in rs[1].json()] == [b, a]


async def test_order_post_is_idempotent(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    lid = await post_listing(client, orgs["rest"], quantity=5)
    h = {**orgs["ngo"], "Idempotency-Key": "0b7f3c1e-7d2a-4c55-9a51-3f6a1e2d4b10"}
    r1 = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=h)
    r2 = await client.post("/api/orders", json={"listing_id": lid, "qty": 2}, headers=h)
    assert (r1.status_code, r2.status_code) == (201, 201)
    assert r1.json()["id"] == r2.json()["id"]
    assert await remaining(db, lid) == 3  # claimed once
