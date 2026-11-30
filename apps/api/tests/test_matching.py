import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient

from app.services.matching import NeedSpec, Offer, match
from app.services.transport import DEFAULT_RATES
from tests.test_needs import need
from tests.test_orders import H, orgs, post_listing  # noqa: F401  (orgs is a fixture)

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
HOME = (23.7808, 90.4152)


def offer(
    qty: float,
    price: int,
    dlng: float = 0.005,
    hours: float = 2,
    name: str = "x",
    pickup_in: float | None = None,  # hours from NOW
) -> Offer:
    return Offer(
        listing_id=uuid.uuid4(),
        title_bn=name,
        org_name_bn=name,
        lat=HOME[0],
        lng=HOME[1] + dlng,
        qty=Decimal(str(qty)),
        unit_price=price,
        deadline=NOW + timedelta(hours=hours),
        pickup_from=None if pickup_in is None else NOW + timedelta(hours=pickup_in),
    )


def spec(qty: float = 50, budget: int = 5000, modes: list[str] | None = None) -> NeedSpec:
    return NeedSpec(
        quantity=Decimal(str(qty)),
        budget=budget,
        window_end=NOW + timedelta(hours=4),
        modes=modes or ["rickshaw", "cng"],
        lat=HOME[0],
        lng=HOME[1],
    )


def test_single_cheapest_first() -> None:
    cheap, dear = offer(60, 20, name="cheap"), offer(60, 40, name="dear")
    out = match(spec(), [dear, cheap, offer(10, 0)], DEFAULT_RATES, NOW)
    assert [m.parts[0].title_bn for m in out] == ["cheap", "dear"]  # the 10-portion one can't cover
    assert out[0].food_cost == 50 * 20
    assert out[0].total_cost == out[0].food_cost + out[0].transport_cost
    assert out[0].transport_mode == "rickshaw"  # cheaper than CNG at this distance


def test_budget_filter_and_donations_only() -> None:
    o = offer(60, 30)  # 1500 food
    assert match(spec(budget=1500), [o], DEFAULT_RATES, NOW) == []  # transport pushes it over
    assert match(spec(budget=2000), [o], DEFAULT_RATES, NOW)
    free = offer(60, 0)
    assert [
        m.parts[0].listing_id for m in match(spec(budget=0), [o, free], DEFAULT_RATES, NOW)
    ] == [free.listing_id]


def test_too_far_and_expired_skipped() -> None:
    far = offer(60, 0, dlng=0.06)  # ~8.6 road km, outside the 5 km radius
    gone = offer(60, 0, hours=-1)
    soon = offer(60, 0, dlng=0.03, hours=0.1)  # 6 minutes left, ~4 km away
    assert match(spec(modes=["rickshaw"]), [far, gone, soon], DEFAULT_RATES, NOW) == []


def test_pair_chosen_when_no_single_covers() -> None:
    a, b = offer(30, 10, dlng=0.005, name="a"), offer(30, 20, dlng=-0.005, name="b")
    out = match(spec(), [a, b, offer(5, 0, name="tiny")], DEFAULT_RATES, NOW)
    assert len(out) == 1  # a+b in either order collapses to one; pairs with "tiny" are short
    m = out[0]
    assert {p.title_bn: p.qty for p in m.parts} == {"a": 30, "b": 20}  # cheaper one filled first
    assert m.food_cost == 30 * 10 + 20 * 20


def test_deadline_infeasible_pair_rejected() -> None:
    # b expires in 3 minutes: no route reaches it in time, so no pair is possible.
    a, b = offer(30, 10), offer(30, 10, dlng=-0.02, hours=0.05)
    assert match(spec(), [a, b], DEFAULT_RATES, NOW) == []


def test_pickup_from_respected() -> None:
    later = offer(60, 0, hours=6, pickup_in=5)  # can't be collected before the window ends
    assert match(spec(), [later], DEFAULT_RATES, NOW) == []
    wait = offer(60, 0, hours=3, pickup_in=1)  # arrive early, wait an hour: still fine
    [m] = match(spec(), [wait], DEFAULT_RATES, NOW)
    assert (m.kind, m.coverage_pct) == ("single", 100)


def test_partial_only_when_nothing_covers() -> None:
    big, small = offer(40, 0, name="80%"), offer(30, 0, name="60%")
    [m] = match(spec(), [big, small], DEFAULT_RATES, NOW)  # 40 + 30 covers 50 as a pair
    assert m.kind == "pair"
    [m] = match(spec(), [big], DEFAULT_RATES, NOW)
    assert (m.kind, m.parts[0].title_bn, m.total_qty, m.coverage_pct) == ("partial", "80%", 40, 80)
    assert match(spec(), [small], DEFAULT_RATES, NOW) == []  # under 70%
    assert [x.kind for x in match(spec(), [big, offer(60, 0)], DEFAULT_RATES, NOW)] == ["single"]


async def test_split_pickup_end_to_end(client: AsyncClient, orgs: dict[str, H]) -> None:  # noqa: F811
    rest, rest2, ngo = orgs["rest"], orgs["rest2"], orgs["ngo"]
    a = await post_listing(client, rest, quantity=30, price_per_unit=10)
    b = await post_listing(client, rest2, quantity=30, price_per_unit=20)
    r = await client.post("/api/needs", json=need(quantity=50, max_budget_total=5000), headers=ngo)
    nid = r.json()["id"]

    assert (await client.get(f"/api/needs/{nid}/matches", headers=orgs["ngo2"])).status_code == 404
    matches = (await client.get(f"/api/needs/{nid}/matches", headers=ngo)).json()
    assert len(matches) == 1 and len(matches[0]["parts"]) == 2
    items = [{"listing_id": p["listing_id"], "qty": p["qty"]} for p in matches[0]["parts"]]
    assert {i["listing_id"] for i in items} == {a, b}

    r = await client.post("/api/orders/group", json={"items": items}, headers=ngo)
    assert r.status_code == 201, r.text
    orders = r.json()
    assert orders[0]["group_id"] and orders[0]["group_id"] == orders[1]["group_id"]

    for o in orders:
        donor = rest if o["listing_id"] == a else rest2
        oid = o["id"]
        r = await client.post(
            f"/api/orders/{oid}/accept", json={"qty": o["qty_requested"]}, headers=donor
        )
        assert r.json()["status"] == "accepted"
        proposal = {"mode": "rider", "cost": 100}
        await client.post(f"/api/orders/{oid}/transport", json=proposal, headers=ngo)
        await client.post(f"/api/orders/{oid}/transport/accept", json={"version": 1}, headers=donor)
        assert (await client.post(f"/api/orders/{oid}/ready", headers=donor)).status_code == 200
        assert (await client.post(f"/api/orders/{oid}/picked-up", headers=ngo)).status_code == 200
        got = {"qty_received": o["qty_requested"], "condition": "ok"}
        r = await client.post(f"/api/orders/{oid}/receive", json=got, headers=ngo)
        assert r.json()["status"] == "completed"


async def test_group_is_all_or_nothing(client: AsyncClient, orgs: dict[str, H]) -> None:  # noqa: F811
    a = await post_listing(client, orgs["rest"], quantity=30)
    b = await post_listing(client, orgs["rest2"], quantity=5)
    items = [{"listing_id": a, "qty": 30}, {"listing_id": b, "qty": 10}]  # b has only 5
    r = await client.post("/api/orders/group", json={"items": items}, headers=orgs["ngo"])
    assert r.json()["detail"] == "not_enough_left"
    browse = (await client.get("/api/listings", headers=orgs["ngo"])).json()["items"]
    assert {x["id"]: x["qty_remaining"] for x in browse}[a] == 30  # first claim rolled back
    dup = {"items": [{"listing_id": a, "qty": 1}, {"listing_id": a, "qty": 1}]}
    r = await client.post("/api/orders/group", json=dup, headers=orgs["ngo"])
    assert r.json()["detail"] == "duplicate_listing"
