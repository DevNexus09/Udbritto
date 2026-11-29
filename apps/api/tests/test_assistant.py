import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Org, User
from app.services.assistant import Tools, history_params
from tests.test_orders import H, orgs, post_listing  # noqa: F401  (orgs is a fixture)
from tests.test_orgs import login


async def tools_for(db: AsyncSession, phone: str) -> Tools:
    user = await db.scalar(select(User).where(User.phone == phone))
    assert user is not None
    org = await db.get(Org, user.org_id) if user.org_id else None
    return Tools(db, user, org, datetime.now(UTC))


async def test_tools_are_read_only() -> None:
    names = {t.name for t in Tools(None, None, None, datetime.now(UTC)).runnable()}  # type: ignore[arg-type]
    assert names == {
        "search_offers",
        "get_my_orders",
        "get_my_listings",
        "get_rules",
        "draft_listing",
        "draft_need",
    }


async def test_tools_never_cross_orgs(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
    sms: list[tuple[str, str]],
) -> None:
    lid = await post_listing(client, orgs["rest"])
    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 5}, headers=orgs["ngo"])
    assert r.status_code == 201

    mine = await tools_for(db, "+8801733333333")  # ngo: sees its own order
    assert json.loads(await mine.get_my_orders())[0]["side"] == "recipient"
    other = await tools_for(db, "+8801744444444")  # ngo2: nothing of ngo's
    assert await other.get_my_orders() == "No orders yet."
    assert other.cards == [{"type": "orders", "orders": []}]
    assert await other.get_my_listings() == "Only restaurants have listings."
    rest2 = await tools_for(db, "+8801755555555")
    assert await rest2.get_my_listings() == "No listings yet."  # not rest's listing

    # A restaurant can't find its own offer, and can't search cooked meals at all.
    rest = await tools_for(db, "+8801722222222")
    assert "Restaurants can only receive" in await rest.search_offers(
        "cooked_meal", 5, "portion", 0
    )
    found = json.loads(await other.search_offers("cooked_meal", 10, "portion", 5000))
    assert found[0]["parts"][0]["listing_id"] == lid

    await login(client, sms, "01766666666")  # no org yet
    nobody = await tools_for(db, "+8801766666666")
    assert "not verified" in await nobody.search_offers("cooked_meal", 1, "portion", 0)
    assert await nobody.get_my_orders() == "The user has no organisation yet."


def test_history_starts_with_user() -> None:
    rows = [("assistant", "a0"), ("user", "u1"), ("assistant", "a1")]
    assert history_params(rows, "u2") == [
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
    ]


async def test_chat_streams_and_limits(
    client: AsyncClient, sms: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[dict[str, Any]]] = []

    async def fake_chat(
        tools: Tools, messages: list[dict[str, Any]]
    ) -> AsyncIterator[dict[str, Any]]:
        seen.append(messages)
        yield {"type": "text", "text": "হ্যাঁ, "}
        yield {"type": "card", "card": {"type": "orders", "orders": []}}
        yield {"type": "text", "text": "বলুন।"}

    monkeypatch.setattr("app.services.assistant.chat", fake_chat)
    monkeypatch.setattr(get_settings(), "assistant_messages_per_user_per_day", 2)
    h = await login(client, sms, "01766666666")

    r = await client.post("/api/assistant/chat", json={"text": "হ্যালো"}, headers=h)
    assert r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert [e["type"] for e in events] == ["text", "card", "text", "done"]

    await client.post("/api/assistant/chat", json={"text": "আবার"}, headers=h)
    assert seen[1] == [
        {"role": "user", "content": "হ্যালো"},
        {"role": "assistant", "content": "হ্যাঁ, বলুন।"},
        {"role": "user", "content": "আবার"},
    ]
    r = await client.post("/api/assistant/chat", json={"text": "৩"}, headers=h)
    assert r.status_code == 429
    assert (await client.post("/api/assistant/chat", json={"text": "x"})).status_code == 401
