import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Org, User
from app.services.assistant import Tools, chat, history_params
from app.services.llm import LLMError, routes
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

    await login(client, "01766666666")  # no org yet
    nobody = await tools_for(db, "+8801766666666")
    assert "not verified" in await nobody.search_offers("cooked_meal", 1, "portion", 0)
    assert await nobody.get_my_orders() == "The user has no organisation yet."


async def test_chat_falls_back_through_routes_and_runs_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        get_settings(),
        "copilot_llm_answer_routes",
        "gemini:g-down, openrouter:nvidia/x:free, gemini:g-last",
    )
    expect = [("gemini", "g-down"), ("openrouter", "nvidia/x:free"), ("gemini", "g-last")]
    assert routes(get_settings().copilot_llm_answer_routes) == expect
    tried: list[str] = []
    args = {
        "category": "cooked_meal",
        "what": "৫০ জনের খাবার",
        "quantity": 50,
        "unit": "portion",
        "max_budget_total": 0,
        "hours_from_now": 3,
    }

    async def fake_post(provider: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        tried.append(model)
        if model == "g-down":
            raise httpx.ConnectError("down")
        if body["messages"][-1]["role"] == "user":
            fn = {"name": "draft_need", "arguments": json.dumps(args)}
            call = {"id": "c1", "type": "function", "function": fn}
            return {
                "finish_reason": "tool_calls",
                "message": {"content": None, "tool_calls": [call]},
            }
        assert body["messages"][-1]["tool_call_id"] == "c1"
        return {"finish_reason": "stop", "message": {"content": "খসড়া তৈরি।"}}

    monkeypatch.setattr("app.services.llm._post", fake_post)
    tools = Tools(None, None, None, datetime.now(UTC))  # type: ignore[arg-type]
    events = [e async for e in chat(tools, [{"role": "user", "content": "খাবার চাই"}])]
    assert [e["type"] for e in events] == ["card", "text"]
    assert events[0]["card"]["draft"]["quantity"] == 50
    assert tried == ["g-down", "nvidia/x:free", "g-down", "nvidia/x:free"]

    async def all_down(provider: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        raise httpx.ConnectError("down")

    monkeypatch.setattr("app.services.llm._post", all_down)
    with pytest.raises(LLMError):
        _ = [e async for e in chat(tools, [{"role": "user", "content": "x"}])]


def test_history_starts_with_user() -> None:
    rows = [("assistant", "a0"), ("user", "u1"), ("assistant", "a1")]
    assert history_params(rows, "u2") == [
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
    ]


async def test_chat_streams_and_limits(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[dict[str, Any]]] = []

    async def fake_chat(
        tools: Tools, messages: list[dict[str, Any]], *_: object
    ) -> AsyncIterator[dict[str, Any]]:
        seen.append(messages)
        yield {"type": "text", "text": "হ্যাঁ, "}
        yield {"type": "card", "card": {"type": "orders", "orders": []}}
        yield {"type": "text", "text": "বলুন।"}

    monkeypatch.setattr("app.services.assistant.chat", fake_chat)
    monkeypatch.setattr(get_settings(), "assistant_messages_per_user_per_day", 2)
    h = await login(client, "01766666666")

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


def _tool_call(name: str = "get_rules", args: str = "{}") -> dict[str, Any]:
    call = {"id": "c1", "type": "function", "function": {"name": name, "arguments": args}}
    return {"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [call]}}


async def test_chat_ends_with_ai_failed_when_routes_hang(monkeypatch: pytest.MonkeyPatch) -> None:
    # Scaled-down clock: 3 routes × 0.05 s each would run past the 0.12 s chat deadline.
    monkeypatch.setattr("app.services.llm.ROUTE_TIMEOUT", 0.05)
    monkeypatch.setattr("app.services.assistant.CHAT_DEADLINE", 0.12)
    monkeypatch.setattr(get_settings(), "copilot_llm_answer_routes", "gemini:a,gemini:b,gemini:c")

    async def hang(provider: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(60)
        raise AssertionError

    monkeypatch.setattr("app.services.llm._post", hang)
    tools = Tools(None, None, None, datetime.now(UTC))  # type: ignore[arg-type]
    start = time.monotonic()
    events = [e async for e in chat(tools, [{"role": "user", "content": "x"}])]
    assert events == [{"type": "error", "code": "ai_failed"}]
    assert time.monotonic() - start < 0.12 + 0.05


async def test_chat_stops_on_disconnect_and_hides_tool_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bodies: list[dict[str, Any]] = []

    async def loop_forever(provider: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
        bodies.append(json.loads(json.dumps(body)))
        return _tool_call()

    async def get_rules(self: Tools) -> str:  # tool name comes from the function name
        raise RuntimeError("secret internals: +8801711111111")

    monkeypatch.setattr("app.services.llm._post", loop_forever)
    monkeypatch.setattr(Tools, "get_rules", get_rules)
    tools = Tools(None, None, None, datetime.now(UTC))  # type: ignore[arg-type]

    # Never disconnects: the model keeps calling tools until MAX_ROUNDS, then ai_failed.
    events = [e async for e in chat(tools, [{"role": "user", "content": "x"}])]
    assert events == [{"type": "error", "code": "ai_failed"}]
    assert bodies[1]["messages"][-1]["content"] == "tool_error"
    assert "secret" not in json.dumps(bodies[1:])

    bodies.clear()

    async def gone() -> bool:
        return True

    events = [e async for e in chat(tools, [{"role": "user", "content": "x"}], gone)]
    assert events == [] and len(bodies) == 1  # one round, then no more paid calls


async def test_draft_listing_shares_parse_quota_and_draft_budget(
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_parse(text: str, now: datetime) -> Any:
        calls.append(text)
        raise AssertionError("no Claude call at quota")

    monkeypatch.setattr("app.services.assistant.parse_listing", fake_parse)
    monkeypatch.setattr(get_settings(), "ai_parses_per_org_per_day", 0)
    rest = await tools_for(db, "+8801722222222")
    assert (await rest.draft_listing("৪০ প্লেট বিরিয়ানি")).startswith("quota_exceeded")
    assert calls == [] and rest.cards == []

    # Two drafts per message, whatever the kind; the third is refused before any work.
    assert (await rest.draft_listing("x")).startswith("quota_exceeded")
    third = await rest.draft_need("cooked_meal", "x", 1, "portion", 0, 1)
    assert third.startswith("draft_limit") and rest.cards == []


async def test_other_orgs_text_is_wrapped_for_the_model(
    client: AsyncClient,
    orgs: dict[str, H],  # noqa: F811
    db: AsyncSession,
) -> None:
    lid = await post_listing(client, orgs["rest"])
    ngo = await tools_for(db, "+8801733333333")
    out = json.loads(await ngo.search_offers("cooked_meal", 10, "portion", 5000))
    part = out[0]["parts"][0]
    assert part["listing_id"] == lid
    assert part["title_bn"].startswith("<<user_text>>")
    assert part["org_name_bn"].endswith("<</user_text>>")
    # The card the user sees keeps the plain text.
    assert "<<" not in ngo.cards[0]["matches"][0]["parts"][0]["title_bn"]

    r = await client.post("/api/orders", json={"listing_id": lid, "qty": 5}, headers=orgs["ngo"])
    assert r.status_code == 201
    assert json.loads(await ngo.get_my_orders())[0]["title"].startswith("<<user_text>>")
