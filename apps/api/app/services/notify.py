"""In-app bell + web push (PLAN Phase 7). Callers commit their own change first, then notify.

Every member of the target orgs gets a bell row; members who haven't muted the type also get a
push on each subscribed device. Push is best-effort: a failure never fails the caller's request.
shortcut: push is sent inline (≈0.2 s per request). Move to a queue if requests feel slow.
"""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal, get_args

import requests
from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Listing, Need, Notification, Org, PushSubscription, User
from app.services.matching import RADIUS_KM, NeedSpec, Offer, match
from app.services.transport import load_rates, near

log = logging.getLogger(__name__)

NotificationType = Literal[
    "order_requested",
    "order_accepted",
    "transport_proposed",
    "deadline_soon",
    "need_match",
    "verification",
]
TYPES: tuple[str, ...] = get_args(NotificationType)
Lang = Literal["bn", "en"]

# type -> lang -> (title, body). Bodies are str.format templates over the payload.
TEXT: dict[str, dict[str, tuple[str, str]]] = {
    "order_requested": {
        "bn": ("নতুন অনুরোধ", '{org} আপনার "{title}" চেয়েছে'),
        "en": ("New request", '{org} requested "{title}"'),
    },
    "order_accepted": {
        "bn": ("অনুরোধ গৃহীত", '{org} "{title}" দিতে রাজি হয়েছে'),
        "en": ("Request accepted", '{org} accepted your request for "{title}"'),
    },
    "transport_proposed": {
        "bn": ("পরিবহনের প্রস্তাব", '{org} "{title}"-এর জন্য পরিবহনের প্রস্তাব দিয়েছে'),
        "en": ("Transport proposed", '{org} proposed transport for "{title}"'),
    },
    "deadline_soon": {
        "bn": ("আর ৩০ মিনিট", '"{title}" নেওয়ার সময় প্রায় শেষ'),
        "en": ("30 minutes left", 'The pickup deadline for "{title}" is close'),
    },
    "need_match": {
        "bn": ("আপনার চাহিদার মতো অফার", '{org}: "{title}"'),
        "en": ("An offer matches your need", '{org}: "{title}"'),
    },
    "verification": {
        "bn": ("যাচাইয়ের ফল", "{status}"),
        "en": ("Verification result", "{status}"),
    },
}
VERIFY: dict[str, dict[str, str]] = {
    "approved": {"bn": "আপনার প্রতিষ্ঠান অনুমোদিত হয়েছে", "en": "Your organisation is approved"},
    "rejected": {"bn": "আবেদন বাতিল হয়েছে, কারণ দেখুন", "en": "Application rejected, see why"},
    "suspended": {"bn": "আপনার প্রতিষ্ঠান স্থগিত", "en": "Your organisation is suspended"},
}


def render(type_: str, payload: dict[str, Any], lang: str) -> tuple[str, str, str]:
    """(title, body, in-app url) for one notification."""
    lang = "en" if lang == "en" else "bn"
    title, body = TEXT[type_][lang]
    params = dict(payload)
    if "status" in params:
        params["status"] = VERIFY.get(params["status"], {}).get(lang, params["status"])
    if "order_id" in payload:
        url = f"/orders/{payload['order_id']}"
    elif type_ == "need_match":
        url = "/needs"
    else:
        url = "/"
    return title, body.format(**params), url


def _send(sub: PushSubscription, data: str) -> int | None:
    """Blocking push. Returns the HTTP status when the subscription is gone, else None."""
    s = get_settings()
    try:
        webpush(
            {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            data,
            vapid_private_key=s.vapid_private_key,
            vapid_claims={"sub": s.vapid_subject},  # fresh dict: webpush adds aud/exp to it
            timeout=5,
            ttl=3600,
        )
    except WebPushException as e:
        code: int | None = e.response.status_code if e.response is not None else None
        if code in (404, 410):
            return code
        log.warning("push failed: %s", code)
    except requests.RequestException:
        log.warning("push failed: network")
    return None


async def _push(db: AsyncSession, users: list[User], type_: str, payload: dict[str, Any]) -> None:
    if not get_settings().vapid_private_key or not users:
        return
    by_id = {u.id: u for u in users}
    subs = (
        await db.scalars(select(PushSubscription).where(PushSubscription.user_id.in_(by_id)))
    ).all()

    async def one(sub: PushSubscription) -> int | None:
        title, body, url = render(type_, payload, by_id[sub.user_id].locale)
        data = json.dumps({"title": title, "body": body, "url": url, "tag": type_})
        return await asyncio.to_thread(_send, sub, data)

    results = await asyncio.gather(*(one(s) for s in subs))
    gone = [s.id for s, r in zip(subs, results, strict=True) if r is not None]
    if gone:  # the browser unsubscribed or the user cleared site data
        await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
        await db.commit()


async def notify(
    db: AsyncSession, org_ids: list[uuid.UUID], type_: str, payload: dict[str, Any]
) -> None:
    users = list((await db.scalars(select(User).where(User.org_id.in_(org_ids)))).all())
    if not users:
        return
    db.add_all(Notification(user_id=u.id, type=type_, payload=payload) for u in users)
    await db.commit()
    await _push(db, [u for u in users if type_ not in u.muted], type_, payload)


async def alert_needs(db: AsyncSession, listing: Listing, donor: Org) -> None:
    """New listing -> open needs nearby that it could fill (PLAN §5.5).

    shortcut: only needs this listing covers on its own; pairs with other listings show up in
    the need's own suggestions. Widen if recipients miss split offers.
    """
    now = datetime.now(UTC)
    q = (
        select(Need, Org)
        .join(Org, Org.id == Need.org_id)
        .where(
            Need.status == "open",
            Need.window_end > now,
            Need.category == listing.kind,  # restaurant needs are ingredient-only (needs router)
            Need.unit == listing.unit,
            Need.org_id != donor.id,
            Org.verification_status == "approved",
            near(donor.lat, donor.lng, RADIUS_KM),
        )
        .limit(200)
    )
    rows = (await db.execute(q)).all()
    if not rows:
        return
    rates = await load_rates(db)
    offer = Offer(
        listing_id=listing.id,
        title_bn=listing.title_bn,
        org_name_bn=donor.name_bn,
        lat=donor.lat,
        lng=donor.lng,
        qty=listing.qty_remaining,
        unit_price=listing.price_per_unit,
        deadline=listing.deadline,
    )
    orgs = {
        need.org_id
        for need, o in rows
        if match(
            NeedSpec(
                quantity=need.quantity,
                budget=need.max_budget_total,
                window_end=need.window_end,
                modes=need.transport_modes,
                lat=o.lat,
                lng=o.lng,
            ),
            [offer],
            rates,
            now,
        )
    }
    if orgs:
        await notify(
            db, list(orgs), "need_match", {"org": donor.name_bn, "title": listing.title_bn}
        )
