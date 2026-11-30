from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Need, Notification
from tests.test_listing_rules import order
from tests.test_listings import meal
from tests.test_needs import need
from tests.test_orders import H, orgs, post_listing  # noqa: F401  (orgs is a fixture)


async def post_need(client: AsyncClient, h: H, **over: object) -> str:
    r = await client.post("/api/needs", json=need(**over), headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def my_need(client: AsyncClient, h: H, nid: str) -> dict[str, object]:
    items = (await client.get("/api/needs/mine", headers=h)).json()["items"]
    return dict(next(n for n in items if n["id"] == nid))


async def alerts(db: AsyncSession, type_: str = "need_match") -> list[dict[str, object]]:
    rows = await db.scalars(select(Notification).where(Notification.type == type_))
    return [n.payload for n in rows.all()]


async def test_orders_fill_and_reopen_a_need(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    rest, rest2, ngo = orgs["rest"], orgs["rest2"], orgs["ngo"]
    nid = await post_need(client, ngo, quantity=50)
    a, b = await post_listing(client, rest), await post_listing(client, rest2)

    r = await client.post(
        "/api/orders", json={"listing_id": a, "qty": 1, "need_id": nid}, headers=orgs["ngo2"]
    )
    assert (r.status_code, r.json()["detail"]) == (409, "need_not_open")  # not ngo2's need

    oa = await order(client, ngo, a, 30, need_id=nid)
    ob = await order(client, ngo, b, 20, need_id=nid)
    await client.post(f"/api/orders/{oa}/accept", json={"qty": 30}, headers=rest)
    n = await my_need(client, ngo, nid)
    assert (n["state"], n["qty_covered"]) == ("open", 30)
    await client.post(f"/api/orders/{ob}/accept", json={"qty": 20}, headers=rest2)
    n = await my_need(client, ngo, nid)
    assert (n["state"], n["qty_covered"]) == ("fulfilled", 50)
    assert len(await alerts(db, "need_fulfilled")) == 1

    r = await client.post(f"/api/orders/{ob}/cancel", json={"reason": "ভ্যান নেই"}, headers=ngo)
    assert r.json()["status"] == "cancelled"
    n = await my_need(client, ngo, nid)
    assert (n["state"], n["qty_covered"]) == ("open", 30)


async def test_need_lifecycle(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    ngo = orgs["ngo"]
    nid = await post_need(client, ngo)
    edit = {k: v for k, v in need(what="৬০ জনের খাবার", quantity=60).items() if k != "category"}
    edit.pop("unit")
    r = await client.patch(f"/api/needs/{nid}", json=edit, headers=ngo)
    assert (r.status_code, r.json()["quantity"]) == (200, 60)
    r = await client.patch(f"/api/needs/{nid}", json={**edit, "quantity": 2.5}, headers=ngo)
    assert r.json()["detail"] == "qty_step_invalid"

    assert (await client.post(f"/api/needs/{nid}/close", headers=ngo)).json()["state"] == "closed"
    r = await client.patch(f"/api/needs/{nid}", json=edit, headers=ngo)
    assert (r.status_code, r.json()["detail"]) == (409, "need_not_open")
    r = await client.post(f"/api/needs/{nid}/close", headers=ngo)
    assert r.json()["detail"] == "need_not_open"
    assert (await client.post(f"/api/needs/{nid}/reopen", headers=ngo)).json()["state"] == "open"
    actions = await db.scalars(select(AuditLog.action).where(AuditLog.entity_id == nid))
    assert sorted(actions.all()) == ["need.closed", "need.open"]

    await client.post(f"/api/needs/{nid}/close", headers=ngo)
    past = datetime.now(UTC) - timedelta(minutes=1)
    await db.execute(
        update(Need)
        .where(Need.id == nid)
        .values(window_start=past - timedelta(hours=1), window_end=past)
    )
    await db.commit()
    r = await client.post(f"/api/needs/{nid}/reopen", headers=ngo)
    assert (r.status_code, r.json()["detail"]) == (409, "need_not_reopenable")


async def test_pair_alert_is_throttled(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    ngo = orgs["ngo"]
    await post_need(client, ngo, quantity=50, max_budget_total=5000)
    await post_listing(client, orgs["rest"], quantity=30, price_per_unit=10)
    assert await alerts(db) == []  # 30 of 50 alone: no alert
    await post_listing(client, orgs["rest2"], quantity=30, price_per_unit=10)
    [a] = await alerts(db)
    assert a["kind"] == "pair"
    await post_listing(client, orgs["rest"], quantity=30, price_per_unit=10)
    assert len(await alerts(db)) == 1  # within 30 min of the last one


async def test_paging_offers_and_match_exclusions(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    nids = [await post_need(client, ngo, quantity=50 + i) for i in range(3)]
    r = (await client.get("/api/needs/mine?limit=2", headers=ngo)).json()
    assert [n["id"] for n in r["items"]] == nids[:0:-1] and r["next_cursor"]
    r = (await client.get(f"/api/needs/mine?cursor={r['next_cursor']}", headers=ngo)).json()
    assert ([n["id"] for n in r["items"]], r["next_cursor"]) == ([nids[0]], None)

    near = (await client.get("/api/needs/near?limit=2", headers=rest)).json()
    assert len(near["items"]) == 2 and near["next_cursor"]

    # "Offer for this need": 5 portions don't match 50, but that NGO is told anyway.
    r = await client.post(
        "/api/listings",
        json=meal(quantity=5, price_per_unit=0, need_id=nids[0]),
        headers=rest,
    )
    assert r.status_code == 201, r.text
    assert len(await alerts(db)) == 1

    # A listing the NGO already ordered from isn't suggested again.
    big = await post_listing(client, rest, quantity=60, price_per_unit=0)
    matches = (await client.get(f"/api/needs/{nids[0]}/matches", headers=ngo)).json()
    assert big in {p["listing_id"] for m in matches for p in m["parts"]}
    await order(client, ngo, big, 1)
    matches = (await client.get(f"/api/needs/{nids[0]}/matches", headers=ngo)).json()
    assert big not in {p["listing_id"] for m in matches for p in m["parts"]}
