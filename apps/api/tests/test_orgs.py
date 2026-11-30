import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import trading_org
from app.models import AuditLog, Org, User, VerificationDoc
from app.routers.orgs import MAX_DOCS_PER_ORG
from app.schemas.orgs import MAX_DOC_BYTES
from app.services import storage
from app.services.auth import hash_password, normalize_phone
from tests.conftest import TestSession
from tests.test_foundations import FakeS3

ADMIN = "+8801900000000"
NGO = {
    "type": "ngo",
    "name_bn": "আশার আলো",
    "lat": 23.7808,
    "lng": 90.4152,
    "address": "রোড ১১, বনানী, ঢাকা",
    "zone": "banani",
    "contact_phone": "০১৮১১-১১১১১১",  # Bangla digits and dashes are normalised
}
RESTAURANT = {
    **NGO,
    "type": "restaurant",
    "name_bn": "ভোজ রেস্তোরাঁ",
    "contact_phone": "01822222222",
    "contact_phone_alt": "01822222223",
}


PASSWORD = "test password 1234"
_PASSWORD_HASH = hash_password(PASSWORD)  # hashed once: argon2 is slow on purpose


async def login(client: AsyncClient, phone: str) -> dict[str, str]:
    """Log in as the test person with this phone, creating a verified account the first time.
    The ADMIN phone gets an admin account (the CLI's job in production)."""
    phone = normalize_phone(phone)
    username = "u" + phone[1:]
    async with TestSession() as s:
        if await s.scalar(select(User.id).where(User.phone == phone)) is None:
            now = datetime.now(UTC)
            s.add(
                User(
                    first_name="Test",
                    last_name=phone[-4:],
                    username=username,
                    email=f"{username}@test.invalid",
                    password_hash=_PASSWORD_HASH,
                    phone=phone,
                    phone_verified_at=now,
                    email_verified_at=now,
                    is_admin=phone == ADMIN,
                )
            )
            await s.commit()
    r = await client.post("/api/auth/login", json={"login": username, "password": PASSWORD})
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


def s3(monkeypatch: pytest.MonkeyPatch, head: dict[str, Any]) -> FakeS3:
    fake = FakeS3(head)
    fake.generate_presigned_url = storage._client().generate_presigned_url  # type: ignore[attr-defined]
    monkeypatch.setattr(storage, "_client", lambda: fake)
    return fake


async def test_ngo_signup_docs_and_approval(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ngo = await login(client, "01711111111")
    r = await client.get("/api/orgs/me", headers=ngo)
    assert r.json() == {"org": None, "role": None, "docs": [], "is_admin": False}

    org_id = await signup(client, ngo, NGO)
    assert (await client.post("/api/orgs", json=NGO, headers=ngo)).status_code == 409

    r = await client.post(
        "/api/orgs/me/docs",
        json={"kind": "ngo_reg", "content_type": "application/pdf", "size": 1000},
        headers=ngo,
    )
    assert r.status_code == 201, r.text
    assert "udbritto-docs" in r.json()["upload_url"]
    doc_id = r.json()["doc"]["id"]
    adm = await login(client, "01900000000")
    detail = (await client.get(f"/api/admin/orgs/{org_id}", headers=adm)).json()
    assert detail["docs"] == []  # not uploaded yet: hidden from admin
    s3(monkeypatch, {"ContentLength": 1000, "ContentType": "application/pdf"})
    r = await client.post(f"/api/orgs/me/docs/{doc_id}/confirm", headers=ngo)
    assert r.status_code == 200, r.text
    await assert_can_trade(db, "+8801711111111", allowed=False)  # pending = demo mode

    assert (await client.get("/api/orgs/me", headers=adm)).json()["is_admin"] is True
    r = await client.get("/api/admin/orgs", headers=adm)
    assert [o["id"] for o in r.json()["items"]] == [org_id]
    r = await client.get(f"/api/admin/orgs/{org_id}", headers=adm)
    detail = r.json()
    assert detail["org"]["contact_phone"] == "+8801811111111"
    assert detail["org"]["contact_phone_alt"] is None
    assert detail["docs"][0]["kind"] == "ngo_reg" and "X-Amz-Signature" in detail["docs"][0]["url"]

    assert await review(client, adm, org_id, "approve") == 200
    me = (await client.get("/api/orgs/me", headers=ngo)).json()
    assert me["org"]["verification_status"] == "approved" and me["role"] == "manager"
    await assert_can_trade(db, "+8801711111111", allowed=True)

    log = (await db.scalars(select(AuditLog).where(AuditLog.action == "org.approve"))).one()
    assert await db.scalar(select(AuditLog.action).where(AuditLog.action != log.action)) == (
        "org.view_members"  # the admin opened the org page above (PLAN AD4)
    )
    assert log.action == "org.approve" and log.detail == {
        "from": "pending",
        "to": "approved",
        "note": None,
    }


async def test_rejected_and_suspended_orgs_cannot_trade(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    rest = await login(client, "01722222222")
    org_id = await signup(client, rest, RESTAURANT)
    adm = await login(client, "01900000000")

    assert await review(client, adm, org_id, "reject") == 422  # note required
    assert await review(client, adm, org_id, "suspend", "x") == 409  # not approved yet
    assert await review(client, adm, org_id, "reject", "লাইসেন্স অস্পষ্ট") == 200
    await assert_can_trade(db, "+8801722222222", allowed=False)
    me = (await client.get("/api/orgs/me", headers=rest)).json()
    assert me["org"]["review_note"] == "লাইসেন্স অস্পষ্ট"

    # A new document sends it back to the queue, once it's confirmed uploaded.
    r = await client.post(
        "/api/orgs/me/docs",
        json={"kind": "trade_licence", "content_type": "image/jpeg", "size": 1000},
        headers=rest,
    )
    me = (await client.get("/api/orgs/me", headers=rest)).json()
    assert me["org"]["verification_status"] == "rejected"
    s3(monkeypatch, {"ContentLength": 1000, "ContentType": "image/jpeg"})
    await client.post(f"/api/orgs/me/docs/{r.json()['doc']['id']}/confirm", headers=rest)
    assert (await client.get("/api/orgs/me", headers=rest)).json()["org"][
        "verification_status"
    ] == "pending"

    assert await review(client, adm, org_id, "approve") == 200
    assert await review(client, adm, org_id, "suspend", "বারবার না আসা") == 200
    await assert_can_trade(db, "+8801722222222", allowed=False)


async def test_access_and_validation(client: AsyncClient, db: AsyncSession) -> None:
    h = await login(client, "01733333333")
    await assert_can_trade(db, "+8801733333333", allowed=False)  # no org at all
    assert (await client.get("/api/admin/orgs", headers=h)).status_code == 403
    assert (await client.get("/api/admin/orgs")).status_code == 401
    r = await client.post(
        "/api/orgs/me/docs",
        json={"kind": "ngo_reg", "content_type": "application/pdf", "size": 1000},
        headers=h,
    )
    assert r.status_code == 404
    # Swapped lat/lng is outside Bangladesh.
    r = await client.post("/api/orgs", json={**NGO, "lat": 90.4, "lng": 23.7}, headers=h)
    assert r.status_code == 422
    adm = await login(client, "01900000000")
    assert (await client.get(f"/api/admin/orgs/{uuid.uuid4()}", headers=adm)).status_code == 404
    bad = await client.post(
        "/api/orgs/me/docs",
        json={"kind": "ngo_reg", "content_type": "text/html", "size": 1},
        headers=h,
    )
    assert bad.status_code == 422


async def test_contact_phone_required_and_validated(client: AsyncClient) -> None:
    h = await login(client, "01744444444")
    no_phone = {k: v for k, v in NGO.items() if k != "contact_phone"}
    assert (await client.post("/api/orgs", json=no_phone, headers=h)).status_code == 422
    r = await client.post("/api/orgs", json=NGO | {"contact_phone": "12345"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (400, "invalid_phone")
    r = await client.post("/api/orgs", json=NGO | {"contact_phone_alt": "999"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (400, "invalid_phone")


async def test_approval_requires_contact_phone(client: AsyncClient, db: AsyncSession) -> None:
    # Orgs created before contact phones existed have none; they can't be approved.
    legacy = Org(**{k: v for k, v in NGO.items() if k != "contact_phone"})
    db.add(legacy)
    await db.commit()
    adm = await login(client, ADMIN)
    r = await client.post(
        f"/api/admin/orgs/{legacy.id}/review", json={"action": "approve"}, headers=adm
    )
    assert (r.status_code, r.json()["detail"]) == (409, "contact_phone_required")
    assert await review(client, adm, str(legacy.id), "reject", "add a phone") == 200


async def test_parallel_create_makes_one_org(client: AsyncClient, db: AsyncSession) -> None:
    h = await login(client, "01755555555")
    rs = await asyncio.gather(*(client.post("/api/orgs", json=NGO, headers=h) for _ in range(2)))
    assert sorted(r.status_code for r in rs) == [201, 409]
    assert next(r for r in rs if r.status_code == 409).json()["detail"] == "already_in_org"
    assert await db.scalar(select(func.count()).select_from(Org)) == 1  # no orphan org


async def test_parallel_docs_respect_limit(client: AsyncClient, db: AsyncSession) -> None:
    h = await login(client, "01766666666")
    assert (await client.post("/api/orgs", json=NGO, headers=h)).status_code == 201
    doc = {"kind": "ngo_reg", "content_type": "application/pdf", "size": 1000}
    rs = await asyncio.gather(
        *(
            client.post("/api/orgs/me/docs", json=doc, headers=h)
            for _ in range(MAX_DOCS_PER_ORG + 3)
        )
    )
    assert sorted(r.status_code for r in rs).count(201) == MAX_DOCS_PER_ORG
    assert await db.scalar(select(func.count()).select_from(VerificationDoc)) == MAX_DOCS_PER_ORG


async def test_bad_upload_is_deleted(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await login(client, "01777777777")
    assert (await client.post("/api/orgs", json=NGO, headers=h)).status_code == 201
    doc = {"kind": "ngo_reg", "content_type": "application/pdf", "size": MAX_DOC_BYTES + 1}
    assert (await client.post("/api/orgs/me/docs", json=doc, headers=h)).status_code == 422
    r = await client.post("/api/orgs/me/docs", json=doc | {"size": 1000}, headers=h)
    doc_id, key = (
        r.json()["doc"]["id"],
        (await db.scalars(select(VerificationDoc))).one().storage_key,
    )
    # The client lied: a bigger file went up anyway.
    fake = s3(monkeypatch, {"ContentLength": MAX_DOC_BYTES + 1, "ContentType": "application/pdf"})
    r = await client.post(f"/api/orgs/me/docs/{doc_id}/confirm", headers=h)
    assert (r.status_code, r.json()["detail"]) == (400, "upload_invalid")
    assert fake.deleted == [key]
    assert await db.scalar(select(func.count()).select_from(VerificationDoc)) == 0
    assert (await client.get("/api/orgs/me", headers=h)).json()["docs"] == []
    r = await client.post(f"/api/orgs/me/docs/{doc_id}/confirm", headers=h)
    assert r.status_code == 404
