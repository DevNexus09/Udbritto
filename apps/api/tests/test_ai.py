from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.config import get_settings
from app.services.listing_parser import ListingDraft, ParseError, apply_safety
from app.services.safety_rules import DEFAULT_HOURS, DHAKA
from tests.test_listings import orgs  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)  # 20:00 in Dhaka


def draft(**over: object) -> ListingDraft:
    base: dict[str, object] = {
        "kind": "cooked_meal",
        "title_bn": "চিকেন বিরিয়ানি",
        "quantity": 40,
        "unit": "portion",
        "price_per_unit": 50,
        "storage": "hot_held",
        "cooked_at": NOW - timedelta(hours=1),
        "expiry_date": None,
        "deadline": NOW + timedelta(hours=2),
        "allergens": [],
        "notes": None,
        "uncertain_fields": [],
    }
    return ListingDraft.model_validate({**base, **over})


def test_deadline_within_cap_untouched() -> None:
    d, cap, clamped = apply_safety(draft(), DEFAULT_HOURS, NOW)
    assert (cap, clamped, d.uncertain_fields) == (NOW + timedelta(hours=3), False, [])


def test_deadline_past_cap_is_clamped() -> None:
    d, cap, clamped = apply_safety(draft(deadline=NOW + timedelta(hours=6)), DEFAULT_HOURS, NOW)
    assert clamped and d.deadline == cap == NOW + timedelta(hours=3)
    assert "deadline" in d.uncertain_fields


def test_missing_cooked_at_flagged() -> None:
    d, cap, clamped = apply_safety(draft(cooked_at=None), DEFAULT_HOURS, NOW)
    assert cap is None and not clamped and "cooked_at" in d.uncertain_fields


def test_kind_storage_mismatch_flagged() -> None:
    d, _, _ = apply_safety(draft(kind="ingredient"), DEFAULT_HOURS, NOW)
    assert "storage" in d.uncertain_fields


async def test_parse_endpoint(
    client: AsyncClient,
    orgs: dict[str, dict[str, str]],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_parse(text: str, now: datetime) -> ListingDraft:
        calls.append(text)
        if text == "fail":
            raise ParseError("ai_failed")
        late = datetime.now(DHAKA) + timedelta(hours=9)
        return draft(cooked_at=datetime.now(UTC) - timedelta(hours=1), deadline=late)

    monkeypatch.setattr("app.routers.ai.parse_listing", fake_parse)
    monkeypatch.setattr(get_settings(), "ai_parses_per_org_per_day", 2)
    url, h = "/api/ai/parse-listing", orgs["rest"]

    r = await client.post(url, json={"text": "৪০ প্লেট বিরিয়ানি, রাত ১০টা"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["clamped"] is True
    assert r.json()["draft"]["deadline"] == r.json()["cap"]

    r = await client.post(url, json={"text": "fail"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (502, "ai_failed")
    r = await client.post(url, json={"text": "third"}, headers=h)
    assert r.status_code == 429  # the failed call still counts
    assert calls == ["৪০ প্লেট বিরিয়ানি, রাত ১০টা", "fail"]

    r = await client.post(url, json={"text": "hello"}, headers=orgs["ngo"])
    assert r.json()["detail"] == "restaurant_only"
