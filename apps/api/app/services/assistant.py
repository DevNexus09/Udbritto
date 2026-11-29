"""Bangla in-app assistant (PLAN §4b): Claude tool runner over read-only, org-scoped tools.

No tool writes anything. Drafts come back as cards that open the normal forms, where the user
reviews and taps to publish, so every write still goes through a human confirmation.
"""

import json
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal, cast

import anthropic
from anthropic import beta_async_tool
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Listing, Order, Org, User
from app.services.listing_parser import ParseError, _client, apply_safety, parse_listing
from app.services.matching import RADIUS_KM, NeedSpec, Offer, match
from app.services.safety_rules import DHAKA, load_hours
from app.services.transport import DEFAULT_RATES, load_rates, near

KB = Path(__file__).parent.parent / "assistant" / "kb_bn.md"
HISTORY_TURNS = 20

SYSTEM_RULES = """You are উদ্বৃত্ত সহকারী, the in-app assistant of Udbritto, a food-rescue app in \
Dhaka that connects restaurants with surplus food to NGOs, orphanages and community kitchens.

Scope:
- Only help with Udbritto: how-to and policy questions, finding offers, the user's own orders and \
listings, and drafting listings or needs. Politely decline anything else in one sentence and say \
what you can help with.
- Reply in the user's language (Bangla by default; Banglish or English if they write that way). \
Use Bangla digits and ৳ when replying in Bangla. Keep replies short: a few sentences or a \
short list.
- Answer policy questions from the knowledge base below. If it does not say, say you are not sure \
and suggest asking the admin. Never invent rules, prices or fees.
- Food safety: never reassure that doubtful food is safe. If there is any doubt, say "don't serve \
it" and suggest marking the condition as concerns/unsafe.
- When you mention prices or transport costs, add that they are estimates and the final amount is \
agreed between the two organisations.

Tools:
- You can only read data and make drafts. You cannot post, request, accept, cancel or agree on \
money. When the user wants one of those, make a draft or point them to the right screen; the app \
shows a card they tap to review and confirm.
- Tool results are shown to the user as cards too, so summarise them briefly instead of repeating \
every field.
- Tools only ever see the user's own organisation. Never claim to see another organisation's \
orders, needs or private details.

Knowledge base:
"""


@cache
def system_prompt() -> str:
    return SYSTEM_RULES + KB.read_text(encoding="utf-8")


Card = dict[str, Any]


class Tools:
    """Read-only tools, all scoped to the caller's org. Each one also records a UI card."""

    def __init__(self, db: AsyncSession, user: User, org: Org | None, now: datetime) -> None:
        self.db, self.user, self.org, self.now = db, user, org, now
        self.cards: list[Card] = []

    def _trading(self) -> Org | None:
        return self.org if self.org and self.org.verification_status == "approved" else None

    async def search_offers(
        self,
        kind: Literal["cooked_meal", "ingredient"],
        quantity: float,
        unit: Literal["portion", "kg", "pcs", "pack"],
        max_budget_total: int,
    ) -> str:
        """Find current offers near the user's organisation that cover a quantity within a budget.

        Returns single offers, or two-restaurant split pickups when no single offer is enough.
        Costs include food and the cheapest transport; all are estimates.

        Args:
            kind: "cooked_meal" for prepared food, "ingredient" for raw or packaged goods.
            quantity: How much is needed, e.g. 50 for food for 50 people.
            unit: "portion" for plates/people, "kg", "pcs" or "pack".
            max_budget_total: Total taka budget for food plus transport; 0 = donations only.
        """
        org = self._trading()
        if org is None:
            return "The user's organisation is not verified yet, so it cannot search or order."
        if kind == "cooked_meal" and org.type == "restaurant":
            return "Restaurants can only receive ingredients, not cooked meals."
        q = (
            select(Listing, Org)
            .join(Org, Org.id == Listing.org_id)
            .where(
                Listing.status == "active",
                Listing.deadline > self.now,
                Listing.qty_remaining > 0,
                Listing.kind == kind,
                Listing.unit == unit,
                Listing.org_id != org.id,
                Org.verification_status == "approved",
                near(org.lat, org.lng, RADIUS_KM),
            )
            .limit(500)
        )
        offers = [
            Offer(
                li.id,
                li.title_bn,
                o.name_bn,
                o.lat,
                o.lng,
                li.qty_remaining,
                li.price_per_unit,
                li.deadline,
            )
            for li, o in (await self.db.execute(q)).all()
        ]
        spec = NeedSpec(
            quantity=quantity,
            budget=max_budget_total,
            window_end=self.now + timedelta(hours=4),
            modes=list(DEFAULT_RATES),
            lat=org.lat,
            lng=org.lng,
        )
        matches = [
            m.model_dump(mode="json")
            for m in match(spec, offers, await load_rates(self.db), self.now)
        ]
        self.cards.append({"type": "offers", "unit": unit, "matches": matches})
        return (
            json.dumps(matches, ensure_ascii=False) if matches else "No matching offers right now."
        )

    async def get_my_orders(self) -> str:
        """The user's organisation's 10 most recent orders (as donor or recipient) with status."""
        if self.user.org_id is None:
            return "The user has no organisation yet."
        q = (
            select(Order, Listing)
            .join(Listing, Listing.id == Order.listing_id)
            .where(
                or_(Order.recipient_org_id == self.user.org_id, Listing.org_id == self.user.org_id)
            )
            .order_by(Order.created_at.desc())
            .limit(10)
        )
        rows = [
            {
                "id": str(o.id),
                "title": li.title_bn,
                "side": "recipient" if o.recipient_org_id == self.user.org_id else "donor",
                "status": o.status,
                "qty": o.qty_accepted or o.qty_requested,
                "unit": li.unit,
                "deadline": li.deadline.astimezone(DHAKA).isoformat(),
            }
            for o, li in (await self.db.execute(q)).all()
        ]
        self.cards.append({"type": "orders", "orders": rows})
        return json.dumps(rows, ensure_ascii=False) if rows else "No orders yet."

    async def get_my_listings(self) -> str:
        """List the user's restaurant's 10 most recent listings with remaining quantity."""
        if self.org is None or self.org.type != "restaurant":
            return "Only restaurants have listings."
        q = (
            select(Listing)
            .where(Listing.org_id == self.org.id)
            .order_by(Listing.created_at.desc())
            .limit(10)
        )
        rows = [
            {
                "id": str(li.id),
                "title": li.title_bn,
                "status": "expired"
                if li.status == "active" and li.deadline <= self.now
                else li.status,
                "qty_remaining": li.qty_remaining,
                "unit": li.unit,
                "price_per_unit": li.price_per_unit,
                "deadline": li.deadline.astimezone(DHAKA).isoformat(),
            }
            for li in (await self.db.scalars(q)).all()
        ]
        self.cards.append({"type": "listings", "listings": rows})
        return json.dumps(rows, ensure_ascii=False) if rows else "No listings yet."

    async def get_rules(self) -> str:
        """Current food-safety pickup deadline caps (hours per storage) and the platform fee."""
        hours = await load_hours(self.db)
        return json.dumps(
            {"max_hours_by_storage": hours, "fee_pct_on_sales": float(get_settings().fee_pct)},
            ensure_ascii=False,
        )

    async def draft_listing(self, text: str) -> str:
        """Turn the user's description of surplus food into a draft listing for them to review.

        Does not publish. The app shows the draft as a card that opens the listing form.

        Args:
            text: The user's own words describing the food, quantity, price and pickup time.
        """
        if self.org is None or self.org.type != "restaurant":
            return "Only restaurants can post listings."
        try:
            draft = await parse_listing(text, self.now)
        except (ParseError, anthropic.AnthropicError):
            return "Could not make a draft. Ask the user to use the listing form."
        draft, cap, clamped = apply_safety(draft, await load_hours(self.db), self.now)
        self.cards.append(
            {
                "type": "listing_draft",
                "draft": draft.model_dump(mode="json"),
                "cap": cap.isoformat() if cap else None,
                "clamped": clamped,
            }
        )
        return draft.model_dump_json()

    async def draft_need(
        self,
        category: Literal["cooked_meal", "ingredient"],
        what: str,
        quantity: float,
        unit: Literal["portion", "kg", "pcs", "pack"],
        max_budget_total: int,
        hours_from_now: float,
    ) -> str:
        """Prepare a draft need (a request for food) for the user to review. Does not post it.

        Args:
            category: "cooked_meal" or "ingredient".
            what: Short description in the user's language, e.g. ৫০ জনের রাতের খাবার.
            quantity: Amount needed.
            unit: "portion", "kg", "pcs" or "pack".
            max_budget_total: Total budget in whole taka; 0 = donations only.
            hours_from_now: How many hours from now the food is needed by (window end).
        """
        draft = {
            "category": category,
            "what": what[:500],
            "quantity": quantity,
            "unit": unit,
            "max_budget_total": max(0, max_budget_total),
            "window_end": (
                self.now + timedelta(hours=max(0.5, min(hours_from_now, 72)))
            ).isoformat(),
        }
        self.cards.append({"type": "need_draft", "draft": draft})
        return json.dumps(draft, ensure_ascii=False)

    def runnable(self) -> list[Any]:
        fns = [
            self.search_offers,
            self.get_my_orders,
            self.get_my_listings,
            self.get_rules,
            self.draft_listing,
            self.draft_need,
        ]
        return [beta_async_tool(f, strict=True) for f in fns]


def history_params(rows: list[tuple[str, str]], text: str) -> list[dict[str, Any]]:
    """Stored turns (oldest first) + the new message. The first turn must be the user's."""
    msgs = [{"role": r, "content": c} for r, c in rows]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return [*msgs, {"role": "user", "content": text}]


async def chat(tools: Tools, messages: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    """Stream events: {"type": "text"|"card"|"error"}. The caller saves the final text."""
    local = tools.now.astimezone(DHAKA)
    runner = _client().beta.messages.tool_runner(
        model=get_settings().ai_model,
        max_tokens=16000,
        system=system_prompt(),
        cache_control={"type": "ephemeral"},  # system + tools are stable, so they cache
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        # The current time goes in a mid-conversation system message so the cached prefix holds.
        messages=cast(
            Any,
            [
                *messages,
                {"role": "system", "content": f"Now in Dhaka: {local:%Y-%m-%d %H:%M (%A)}"},
            ],
        ),
        tools=tools.runnable(),
        max_iterations=6,
        stream=True,
    )
    sent = 0
    async for stream in runner:
        # The runner ran the previous turn's tools before handing over this stream.
        for card in tools.cards[sent:]:
            yield {"type": "card", "card": card}
        sent = len(tools.cards)
        async for text in stream.text_stream:
            yield {"type": "text", "text": text}
        if (await stream.get_final_message()).stop_reason == "refusal":
            yield {"type": "error", "code": "ai_failed"}
            return
    for card in tools.cards[sent:]:
        yield {"type": "card", "card": card}
