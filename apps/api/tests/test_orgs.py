import uuid

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.deps import trading_org
from app.models import AuditLog, User
from tests.test_auth import last_code

ADMIN = "+8801900000000"
NGO = {
    "type": "ngo",
    "name_bn": "আশার আলো",
    "lat": 23.7808,
    "lng": 90.4152,
    "address": "রোড ১১, বনানী, ঢাকা",
    "zone": "banani",
}
RESTAURANT = {**NGO, "type": "restaurant", "name_bn": "ভোজ রেস্তোরাঁ"}


@pytest.fixture(autouse=True)
def _admin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "admin_phones", [ADMIN])


async def login(client: AsyncClient, sms: list[tuple[str, str]], phone: str) -> dict[str, str]:
    await client.post("/api/auth/otp/send", json={"phone": phone})
    r = await client.post("/api/auth/otp/verify", json={"phone": phone, "code": last_code(sms)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def signup(client: AsyncClient, h: dict[str, str], body: dict[str, object]) -> str:
    r = await client.post("/api/orgs", json=body, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["verification_status"] == "pending"
    org_id: str = r.json()["id"]
    return org_id


async def review(
    client: AsyncClient, h: dict[str, str], org_id: str, action: str, note: str | None = None
) -> int:
    r = await client.post(
        f"/api/admin/orgs/{org_id}/review", json={"action": action, "note": note}, headers=h
    )
    return r.status_code


async def assert_can_trade(db: AsyncSession, phone: str, allowed: bool) -> None:
    db.expire_all()  # the org may be cached from an earlier call, before the admin approved it
    user = (await db.scalars(select(User).where(User.phone == phone))).one()
    if allowed:
        await trading_org(user, db)
        return
    with pytest.raises(HTTPException) as e:
        await trading_org(user, db)
    assert e.value.status_code == 403 and e.value.detail == "org_not_verified"


async def test_ngo_signup_docs_and_approval(
    client: AsyncClient, sms: list[tuple[str, str]], db: AsyncSession
) -> None:
    ngo = await login(client, sms, "01711111111")
    r = await client.get("/api/orgs/me", headers=ngo)
    assert r.json() == {"org": None, "role": None, "docs": [], "is_admin": False}

    org_id = await signup(client, ngo, NGO)
    assert (await client.post("/api/orgs", json=NGO, headers=ngo)).status_code == 409

    r = await client.post(
        "/api/orgs/me/docs",
        json={"kind": "ngo_reg", "content_type": "application/pdf"},
        headers=ngo,
    )
    assert r.status_code == 201, r.text
    assert "udbritto-docs" in r.json()["upload_url"]
    await assert_can_trade(db, "+8801711111111", allowed=False)  # pending = demo mode

    adm = await login(client, sms, "01900000000")
    assert (await client.get("/api/orgs/me", headers=adm)).json()["is_admin"] is True
    r = await client.get("/api/admin/orgs", headers=adm)
    assert [o["id"] for o in r.json()] == [org_id]
    r = await client.get(f"/api/admin/orgs/{org_id}", headers=adm)
    detail = r.json()
    assert detail["member_phones"] == ["+8801711111111"]
    assert detail["docs"][0]["kind"] == "ngo_reg" and "X-Amz-Signature" in detail["docs"][0]["url"]

    assert await review(client, adm, org_id, "approve") == 200
    me = (await client.get("/api/orgs/me", headers=ngo)).json()
    assert me["org"]["verification_status"] == "approved" and me["role"] == "manager"
    await assert_can_trade(db, "+8801711111111", allowed=True)

    log = (await db.scalars(select(AuditLog))).one()
    assert log.action == "org.approve" and log.detail == {
        "from": "pending",
        "to": "approved",
        "note": None,
    }


async def test_rejected_and_suspended_orgs_cannot_trade(
    client: AsyncClient, sms: list[tuple[str, str]], db: AsyncSession
) -> None:
    rest = await login(client, sms, "01722222222")
    org_id = await signup(client, rest, RESTAURANT)
    adm = await login(client, sms, "01900000000")

    assert await review(client, adm, org_id, "reject") == 422  # note required
    assert await review(client, adm, org_id, "suspend", "x") == 409  # not approved yet
    assert await review(client, adm, org_id, "reject", "লাইসেন্স অস্পষ্ট") == 200
    await assert_can_trade(db, "+8801722222222", allowed=False)
    me = (await client.get("/api/orgs/me", headers=rest)).json()
    assert me["org"]["review_note"] == "লাইসেন্স অস্পষ্ট"

    # A new document sends it back to the queue.
    await client.post(
        "/api/orgs/me/docs",
        json={"kind": "trade_licence", "content_type": "image/jpeg"},
        headers=rest,
    )
    assert (await client.get("/api/orgs/me", headers=rest)).json()["org"][
        "verification_status"
    ] == "pending"

    assert await review(client, adm, org_id, "approve") == 200
    assert await review(client, adm, org_id, "suspend", "বারবার না আসা") == 200
    await assert_can_trade(db, "+8801722222222", allowed=False)


async def test_access_and_validation(
    client: AsyncClient, sms: list[tuple[str, str]], db: AsyncSession
) -> None:
    h = await login(client, sms, "01733333333")
    await assert_can_trade(db, "+8801733333333", allowed=False)  # no org at all
    assert (await client.get("/api/admin/orgs", headers=h)).status_code == 403
    assert (await client.get("/api/admin/orgs")).status_code == 401
    r = await client.post(
        "/api/orgs/me/docs", json={"kind": "ngo_reg", "content_type": "application/pdf"}, headers=h
    )
    assert r.status_code == 404
    # Swapped lat/lng is outside Bangladesh.
    r = await client.post("/api/orgs", json={**NGO, "lat": 90.4, "lng": 23.7}, headers=h)
    assert r.status_code == 422
    adm = await login(client, sms, "01900000000")
    assert (await client.get(f"/api/admin/orgs/{uuid.uuid4()}", headers=adm)).status_code == 404
    bad = await client.post(
        "/api/orgs/me/docs", json={"kind": "ngo_reg", "content_type": "text/html"}, headers=h
    )
    assert bad.status_code == 422
