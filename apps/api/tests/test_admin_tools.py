"""PLAN Phase 6 admin console: users (AD1), moderation (AD2), audit (AD3/AD4), paging (AD6)."""

# ruff: noqa: F811  (orgs is a pytest fixture imported from test_orders)
from httpx import AsyncClient

from tests.test_order_lifecycle import order, step
from tests.test_orders import H, orgs, post_listing  # noqa: F401
from tests.test_orgs import PASSWORD

REST_USER = "u8801722222222"


async def user_id(client: AsyncClient, admin: H, q: str) -> str:
    r = await client.get("/api/admin/users", params={"q": q}, headers=admin)
    assert r.status_code == 200, r.text
    (u,) = r.json()["items"]
    return str(u["id"])


async def test_search_suspend_and_reset(client: AsyncClient, orgs: dict[str, H]) -> None:
    admin, rest = orgs["admin"], orgs["rest"]
    page = (await client.get("/api/admin/users?limit=2", headers=admin)).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    nxt = await client.get(f"/api/admin/users?limit=2&cursor={page['next_cursor']}", headers=admin)
    assert {u["id"] for u in nxt.json()["items"]}.isdisjoint(u["id"] for u in page["items"])
    hit = (await client.get("/api/admin/users?q=01722222222", headers=admin)).json()["items"]
    assert [u["username"] for u in hit] == [REST_USER] and hit[0]["org_name_bn"]
    assert (await client.get("/api/admin/users?q=%25", headers=admin)).json()["items"] == []

    uid = await user_id(client, admin, REST_USER)
    assert (await client.get("/api/admin/users", headers=rest)).status_code == 403
    admin_id = await user_id(client, admin, "u8801900000000")
    r = await client.post(
        f"/api/admin/users/{admin_id}/suspend", json={"reason": "x?"}, headers=admin
    )
    assert r.json()["detail"] == "admin_target"

    r = await client.post(
        f"/api/admin/users/{uid}/suspend", json={"reason": "fraud"}, headers=admin
    )
    assert r.status_code == 200 and r.json()["suspend_reason"] == "fraud"
    assert (await client.get("/api/auth/me", headers=rest)).json()["detail"] == "account_suspended"
    login = {"login": REST_USER, "password": PASSWORD}
    r = await client.post("/api/auth/login", json=login)
    assert (r.status_code, r.json()["detail"]) == (403, "account_suspended")
    await client.post(f"/api/admin/users/{uid}/unsuspend", headers=admin)
    assert (await client.post("/api/auth/login", json=login)).status_code == 200

    r = await client.post(f"/api/admin/users/{uid}/password-reset", headers=admin)
    assert r.status_code == 202, r.text

    log = (await client.get(f"/api/admin/audit?entity={uid}", headers=admin)).json()["items"]
    assert [a["action"] for a in log] == ["user.password_reset", "user.unsuspend", "user.suspend"]
    assert log[0]["actor_username"] == "u8801900000000"
    users = (await client.get("/api/admin/audit?action=user.", headers=admin)).json()["items"]
    assert len(users) == 3


async def test_takedown_and_force_cancel(client: AsyncClient, orgs: dict[str, H]) -> None:
    admin, rest, ngo = orgs["admin"], orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)
    requested = await order(client, ngo, lid)
    accepted = await order(client, ngo, lid)
    await step(client, rest, accepted, "accept", {"qty": 5})

    url = f"/api/admin/orders/{accepted}/cancel"
    assert (await client.post(url, json={"reason": "ঝামেলা"}, headers=rest)).status_code == 403
    r = await client.post(url, json={"reason": "ঝামেলা"}, headers=admin)
    assert (r.json()["status"], r.json()["cancel_reason"]) == ("cancelled", "ঝামেলা")
    assert (await client.post(url, json={"reason": "again"}, headers=admin)).status_code == 409

    url = f"/api/admin/listings/{lid}/takedown"
    r = await client.post(url, json={"reason": "নিষিদ্ধ খাবার"}, headers=admin)
    assert r.json()["state"] == "withdrawn"
    got = (await client.get(f"/api/orders/{requested}", headers=ngo)).json()
    assert got["status"] == "cancelled" and got["events"][-1]["actor_kind"] == "admin"
    notes = (await client.get("/api/notifications", headers=rest)).json()["items"]
    assert "listing_removed" in {n["type"] for n in notes}
    assert (await client.post(url, json={"reason": "again"}, headers=admin)).status_code == 409

    disputes = (await client.get("/api/admin/orders?status=cancelled", headers=admin)).json()
    assert {o["id"] for o in disputes["items"]} == {requested, accepted}


async def test_org_search_and_member_view_is_audited(
    client: AsyncClient, orgs: dict[str, H]
) -> None:
    admin = orgs["admin"]
    assert (await client.get("/api/admin/orgs", headers=admin)).json()["items"] == []  # pending
    found = (await client.get("/api/admin/orgs?status=all&q=অন্য", headers=admin)).json()
    assert [o["name_bn"] for o in found["items"]] == ["অন্য রেস্তোরাঁ"]
    by_member = await client.get(f"/api/admin/orgs?status=all&q={REST_USER}", headers=admin)
    (org,) = by_member.json()["items"]

    detail = (await client.get(f"/api/admin/orgs/{org['id']}", headers=admin)).json()
    assert [m["username"] for m in detail["members"]] == [REST_USER]
    assert detail["members"][0]["phone"] == "+8801722222222"
    log = (await client.get(f"/api/admin/audit?entity={org['id']}", headers=admin)).json()
    assert "org.view_members" in [a["action"] for a in log["items"]]
