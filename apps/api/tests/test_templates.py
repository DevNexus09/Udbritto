"""Repeat-offer templates and the Dhaka-local reminder job."""

# ruff: noqa: F811  (orgs is a pytest fixture imported from test_listings)
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import ListingTemplate
from app.routers.jobs import _listing_reminders
from tests.test_listings import meal, orgs  # noqa: F401

H = dict[str, str]
URL = "/api/listings/templates"
TUESDAY = 2  # Mon=1 … Sun=64


async def listing(client: AsyncClient, h: H) -> str:
    r = await client.post("/api/listings", json=meal(), headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def template(client: AsyncClient, h: H, lid: str, weekdays: int = 127) -> dict[str, object]:
    body = {"listing_id": lid, "weekdays": weekdays, "remind_at": "05:30"}
    r = await client.post(URL, json=body, headers=h)
    assert r.status_code == 201, r.text
    return dict(r.json())


async def test_template_crud_and_limit(client: AsyncClient, orgs: dict[str, H]) -> None:
    rest, rest2 = orgs["rest"], orgs["rest2"]
    lid = await listing(client, rest)
    t = await template(client, rest, lid)
    assert (t["title_bn"], t["weekdays"], t["remind_at"], t["active"]) == (
        "চিকেন বিরিয়ানি",
        127,
        "05:30:00",
        True,
    )

    r = await client.post(
        URL, json={"listing_id": lid, "weekdays": 1, "remind_at": "05:30"}, headers=rest2
    )
    assert (r.status_code, r.json()["detail"]) == (404, "listing_not_found")
    r = await client.post(
        URL, json={"listing_id": lid, "weekdays": 0, "remind_at": "05:30"}, headers=rest
    )
    assert r.status_code == 422
    r = await client.post(
        URL, json={"listing_id": lid, "weekdays": 1, "remind_at": "05:30"}, headers=orgs["ngo"]
    )
    assert r.json()["detail"] == "restaurant_only"

    for _ in range(9):
        await template(client, rest, lid)
    r = await client.post(
        URL, json={"listing_id": lid, "weekdays": 1, "remind_at": "05:30"}, headers=rest
    )
    assert (r.status_code, r.json()["detail"]) == (409, "template_limit")
    assert len((await client.get(URL, headers=rest)).json()) == 10
    assert (await client.get(URL, headers=rest2)).json() == []

    r = await client.patch(f"{URL}/{t['id']}", json={"active": False}, headers=rest)
    assert (r.status_code, r.json()["active"], r.json()["weekdays"]) == (200, False, 127)
    r = await client.patch(f"{URL}/{t['id']}", json={"active": True}, headers=rest2)
    assert (r.status_code, r.json()["detail"]) == (404, "template_not_found")
    assert (await client.delete(f"{URL}/{t['id']}", headers=rest2)).status_code == 404
    assert (await client.delete(f"{URL}/{t['id']}", headers=rest)).status_code == 204
    assert len((await client.get(URL, headers=rest)).json()) == 9


async def test_reminder_fires_once_on_dhaka_weekday(
    client: AsyncClient, orgs: dict[str, H], db: AsyncSession
) -> None:
    rest = orgs["rest"]
    t = await template(client, rest, await listing(client, rest), weekdays=TUESDAY)
    # 2026-12-01 is a Tuesday in Dhaka; 05:30 there is 23:30 UTC on Monday.
    before = datetime(2026, 11, 30, 23, 29, tzinfo=UTC)
    after = datetime(2026, 11, 30, 23, 31, tzinfo=UTC)

    assert await _listing_reminders(db, before) == {"reminded": 0}
    assert await _listing_reminders(db, after) == {"reminded": 1}
    assert await _listing_reminders(db, after) == {"reminded": 0}  # once per Dhaka day

    notes = (await client.get("/api/notifications", headers=rest)).json()["items"]
    assert [n["url"] for n in notes if n["type"] == "listing_reminder"] == [
        f"/listings/new?template={t['id']}"
    ]

    # Next Tuesday, but paused: nothing.
    await db.execute(update(ListingTemplate).values(active=False))
    await db.commit()
    assert await _listing_reminders(db, datetime(2026, 12, 7, 23, 31, tzinfo=UTC)) == {
        "reminded": 0
    }


async def test_reminder_job_endpoint(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "jobs_secret", "s" * 32)
    r = await client.post(
        "/api/internal/jobs/listing-reminders", headers={"X-Job-Secret": "s" * 32}
    )
    assert (r.status_code, r.json()) == (200, {"reminded": 0})
