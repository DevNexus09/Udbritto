import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from botocore.exceptions import ClientError  # type: ignore[import-untyped]
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuditLog, Listing, Notification, Org
from app.routers import listings as listings_router
from app.services import storage
from app.services.listing_parser import ListingDraft
from tests.test_ai import draft
from tests.test_listings import meal
from tests.test_orders import H, orgs, post_listing  # noqa: F401  (orgs is a fixture)
from tests.test_orgs import RESTAURANT, login, review, signup


async def order(client: AsyncClient, h: H, lid: str, qty: float = 10, **over: object) -> str:
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": qty, **over}, headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def status(client: AsyncClient, h: H, oid: str) -> str:
    return str((await client.get(f"/api/orders/{oid}", headers=h)).json()["status"])


async def count(db: AsyncSession, type_: str) -> int:
    return await db.scalar(select(func.count()).where(Notification.type == type_)) or 0


async def test_withdraw_cancels_orders_and_needs_force(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    rest, ngo, ngo2 = orgs["rest"], orgs["ngo"], orgs["ngo2"]
    a = await post_listing(client, rest)
    asked = await order(client, ngo, a)
    r = await client.post(f"/api/listings/{a}/withdraw", headers=rest)
    assert r.json()["state"] == "withdrawn"
    assert await status(client, ngo, asked) == "cancelled"
    assert await count(db, "order_cancelled") == 1

    b = await post_listing(client, rest)
    asked, taken = await order(client, ngo, b), await order(client, ngo2, b)
    await client.post(f"/api/orders/{taken}/accept", json={"qty": 10}, headers=rest)
    r = await client.post(f"/api/listings/{b}/withdraw", json={}, headers=rest)
    assert (r.status_code, r.json()["detail"]) == (409, "listing_has_active_orders")
    assert await status(client, ngo, asked) == "requested"  # nothing changed
    r = await client.post(f"/api/listings/{b}/withdraw", json={"force": True}, headers=rest)
    assert r.json()["state"] == "withdrawn"
    assert [await status(client, ngo, asked), await status(client, ngo2, taken)] == [
        "cancelled",
        "cancelled",
    ]
    assert await count(db, "order_cancelled") == 3
    log = await db.scalar(select(AuditLog).where(AuditLog.entity_id == b))
    assert log is not None and log.detail["force"] is True


async def test_edits_cant_rewrite_orders(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    rest, ngo = orgs["rest"], orgs["ngo"]
    lid = await post_listing(client, rest)
    oid = await order(client, ngo, lid)
    r = await client.put(f"/api/listings/{lid}", json=meal(unit="pcs"), headers=rest)
    assert (r.status_code, r.json()["detail"]) == (409, "listing_locked_fields")
    r = await client.put(f"/api/listings/{lid}", json=meal(title_bn="নতুন নাম"), headers=rest)
    assert r.status_code == 200, r.text
    o = (await client.get(f"/api/orders/{oid}", headers=ngo)).json()
    assert (o["listing_title"], o["unit"]) == ("চিকেন বিরিয়ানি", "portion")
    log = await db.scalar(select(AuditLog).where(AuditLog.action == "listing.edit"))
    assert log is not None and "title_bn" in log.detail["fields"]
    assert "unit" not in log.detail["fields"]


async def test_create_is_idempotent_and_alerts_cant_fail_it(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_: object) -> None:
        raise RuntimeError("alert failed")

    monkeypatch.setattr(listings_router, "alert_needs", broken)
    h = {**orgs["rest"], "Idempotency-Key": str(uuid.uuid4())}
    first = await client.post("/api/listings", json=meal(), headers=h)
    again = await client.post("/api/listings", json=meal(), headers=h)
    assert first.status_code == again.status_code == 201
    assert first.json() == again.json()
    assert len((await client.get("/api/listings/mine", headers=orgs["rest"])).json()) == 1


class FakeS3:
    def __init__(self, uploaded: set[str]) -> None:
        self.uploaded = uploaded
        self.deleted: list[str] = []

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if Key not in self.uploaded:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {"ContentLength": 1000, "ContentType": "image/jpeg"}

    def delete_object(self, Bucket: str, Key: str) -> None:  # noqa: N803
        self.deleted.append(Key)


async def test_photos_must_be_uploaded_and_rate_limited(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rest = orgs["rest"]
    me = (await client.get("/api/orgs/me", headers=rest)).json()["org"]["id"]
    good, missing = f"listings/{me}/a.jpg", f"listings/{me}/b.jpg"
    monkeypatch.setattr(storage, "_client", lambda: FakeS3({good}))
    r = await client.post("/api/listings", json=meal(photos=[missing]), headers=rest)
    assert (r.status_code, r.json()["detail"]) == (400, "upload_invalid")
    assert (await client.post("/api/listings", json=meal(photos=[good]), headers=rest)).is_success

    monkeypatch.setattr(listings_router, "presign_photo_upload", lambda *_: "https://upload")
    listings_router.PHOTO_THROTTLE.counts.clear()
    body = {"content_type": "image/jpeg", "size": 200_000}
    for _ in range(30):
        assert (await client.post("/api/listings/photos", json=body, headers=rest)).is_success
    r = await client.post("/api/listings/photos", json=body, headers=rest)
    assert r.status_code == 429
    big = {**body, "size": 3 * 1024 * 1024}
    assert (await client.post("/api/listings/photos", json=big, headers=rest)).status_code == 422


async def test_orphan_photo_job(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lid = await post_listing(client, orgs["rest"])
    await db.execute(
        update(Listing).where(Listing.id == lid).values(photos=["listings/x/used.jpg"])
    )
    await db.commit()
    old, new = datetime.now(UTC) - timedelta(hours=25), datetime.now(UTC)
    objects = [
        ("listings/x/used.jpg", old),
        ("listings/x/orphan.jpg", old),
        ("listings/x/fresh.jpg", new),  # maybe still being published
    ]
    deleted: list[str] = []
    monkeypatch.setattr("app.routers.jobs.list_objects", lambda *_: objects)
    monkeypatch.setattr("app.routers.jobs.delete_objects", lambda _, keys: deleted.extend(keys))
    monkeypatch.setattr(get_settings(), "jobs_secret", "s" * 32)
    r = await client.post("/api/internal/jobs/orphan-photos", headers={"X-Job-Secret": "s" * 32})
    assert r.json() == {"checked": 2, "deleted": 1}
    assert deleted == ["listings/x/orphan.jpg"]


async def test_browse_nearest_first_paged_and_own_hidden(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, ngo = orgs["admin"], orgs["ngo"]
    far_h = await login(client, "01766666666")
    far_body = {**RESTAURANT, "name_bn": "দূরের রেস্তোরাঁ", "lng": 90.46}  # ~6.5 road km
    assert await review(client, admin, await signup(client, far_h, far_body), "approve") == 200
    far = await db.scalar(select(Org).where(Org.name_bn == "দূরের রেস্তোরাঁ"))
    assert far is not None
    now = datetime.now(UTC)
    db.add_all(
        Listing(
            org_id=far.id,
            kind="ingredient",
            title_bn=f"দূরের {i}",
            quantity=Decimal(5),
            qty_remaining=Decimal(5),
            unit="kg",
            storage="whole_produce",
            pickup_from=now,
            deadline=now + timedelta(minutes=30 + i),
        )
        for i in range(501)
    )
    await db.commit()
    near = await post_listing(client, orgs["rest"])  # deadline in 2 h: later than most far ones

    r = await client.get("/api/listings?limit=100", headers=ngo)
    page1 = r.json()
    assert page1["items"][0]["id"] == near
    assert len(page1["items"]) == 100 and page1["next_cursor"]
    r = await client.get(f"/api/listings?limit=100&cursor={page1['next_cursor']}", headers=ngo)
    page2 = r.json()["items"]
    assert not {x["id"] for x in page1["items"]} & {x["id"] for x in page2}
    assert (await client.get("/api/listings?cursor=!!", headers=ngo)).status_code == 400

    # The far restaurant sees ingredients, but not its own.
    own = (await client.get("/api/listings?limit=100", headers=far_h)).json()["items"]
    assert all(x["org_id"] != str(far.id) for x in own)

    # Viewers without an approved org only see the pilot zone.
    demo = await login(client, "01777777777")
    assert (await client.get("/api/listings", headers=demo)).json()["items"]
    monkeypatch.setattr(get_settings(), "pilot_bbox", (22.0, 91.0, 22.5, 91.5))
    assert (await client.get("/api/listings", headers=demo)).json()["items"] == []


async def test_ai_parse_quota_privacy_and_single_use(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_parse(text: str, now: datetime) -> ListingDraft:
        return draft(quantity=40.4)

    monkeypatch.setattr("app.routers.ai.parse_listing", fake_parse)
    monkeypatch.setattr(get_settings(), "ai_parses_per_org_per_day", 5)
    url, rest = "/api/ai/parse-listing", orgs["rest"]
    rs = await asyncio.gather(
        *(client.post(url, json={"text": f"খাবার {i}"}, headers=rest) for i in range(8))
    )
    assert sorted(r.status_code for r in rs) == [200] * 5 + [429] * 3
    assert {r.json()["detail"] for r in rs if r.status_code == 429} == {"ai_quota"}
    ok = next(r.json() for r in rs if r.status_code == 200)
    assert ok["draft"]["quantity"] == 40  # rounded to the unit step
    log = await db.get(AuditLog, ok["parse_id"])
    assert log is not None and "text" not in log.detail and len(log.detail["sha256"]) == 64

    body = meal(ai_parse_id=ok["parse_id"])
    assert (await client.post("/api/listings", json=body, headers=rest)).status_code == 201
    r = await client.post("/api/listings", json=body, headers=rest)
    assert (r.status_code, r.json()["detail"]) == (409, "ai_parse_used")
