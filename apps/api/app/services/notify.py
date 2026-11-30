"""In-app bell + web push (PLAN Phase 7). Callers commit their own change first, then notify.

Every member of the target orgs gets a bell row; members who haven't muted the type also get a
push on each subscribed device. Push is best-effort: a failure never fails the caller's request.
shortcut: push is sent inline (≈0.2 s per request). Move to a queue if requests feel slow.
"""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, get_args

import requests
from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Listing, Need, Notification, Org, PushSubscription, User
from app.services.matching import match
from app.services.needs import to_offer, to_spec
from app.services.transport import load_rates, near

log = logging.getLogger(__name__)

NotificationType = Literal[
    "order_requested",
    "order_accepted",
    "transport_proposed",
    "order_cancelled",
    "deadline_soon",
    "need_match",
    "need_fulfilled",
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
    "order_cancelled": {
        "bn": ("অর্ডার বাতিল", '{org} "{title}" অর্ডারটি বাতিল করেছে'),
        "en": ("Order cancelled", '{org} cancelled the order for "{title}"'),
    },
    "deadline_soon": {
        "bn": ("আর ৩০ মিনিট", '"{title}" নেওয়ার সময় প্রায় শেষ'),
        "en": ("30 minutes left", 'The pickup deadline for "{title}" is close'),
    },
    "need_match": {
        "bn": ("আপনার চাহিদার মতো অফার", '{org}: "{title}"'),
        "en": ("An offer matches your need", '{org}: "{title}"'),
    },
    "need_fulfilled": {
        "bn": ("চাহিদা পূরণ হয়েছে", '"{what}"-এর পুরো পরিমাণ নিশ্চিত হয়েছে'),
        "en": ("Need covered", 'Orders now cover all of "{what}"'),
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
    elif type_ in ("need_match", "need_fulfilled"):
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


ALERT_EVERY = timedelta(minutes=30)  # at most one need_match alert per need


async def alert_needs(db: AsyncSession, listing: Listing, donor: Org) -> None:
    """New listing -> open needs nearby that it fills, alone or with one other listing as a
    split pickup (PLAN M5). Throttled per need."""
    now = datetime.now(UTC)
    radius = get_settings().match_radius_km
    fresh = or_(Need.alerted_at.is_(None), Need.alerted_at < now - ALERT_EVERY)
    q = (
        select(Need, Org)
        .join(Org, Org.id == Need.org_id)
        .where(
            Need.status == "open",
            Need.window_end > now,
            Need.category == listing.kind,  # restaurant needs are ingredient-only (needs router)
            Need.unit == listing.unit,
            Need.org_id != donor.id,
            fresh,
            Org.verification_status == "approved",
            near(donor.lat, donor.lng, radius),
        )
        .limit(200)
    )
    rows = (await db.execute(q)).all()
    if not rows:
        return
    # Partners for a split pickup: both stops sit within `radius` of the need, so within 2x of us.
    q2 = (
        select(Listing, Org)
        .join(Org, Org.id == Listing.org_id)
        .where(
            Listing.status == "active",
            Listing.deadline > now,
            Listing.qty_remaining > 0,
            Listing.kind == listing.kind,
            Listing.unit == listing.unit,
            Listing.id != listing.id,
            Org.verification_status == "approved",
            near(donor.lat, donor.lng, 2 * radius),
        )
        .limit(200)
    )
    partners = [(to_offer(li, o), li.org_id) for li, o in (await db.execute(q2)).all()]
    rates = await load_rates(db)
    offer = to_offer(listing, donor)
    hits: dict[str, set[uuid.UUID]] = {"single": set(), "pair": set()}  # kind -> need ids
    owner = {}
    for need, o in rows:
        others = [p for p, org_id in partners if org_id != need.org_id]
        for m in match(to_spec(need, o), [offer, *others], rates, now):
            if m.kind != "partial" and any(p.listing_id == listing.id for p in m.parts):
                hits[m.kind].add(need.id)
                owner[need.id] = need.org_id
                break
    if not owner:
        return
    # Claimed in one UPDATE, so two listings posted together can't both alert the same need.
    claimed = set(
        (
            await db.scalars(
                update(Need)
                .where(Need.id.in_(owner), fresh)
                .values(alerted_at=now)
                .returning(Need.id)
            )
        ).all()
    )
    await db.commit()
    for kind, ids in hits.items():
        if orgs := {owner[i] for i in ids & claimed}:
            payload = {"org": donor.name_bn, "title": listing.title_bn, "kind": kind}
            await notify(db, list(orgs), "need_match", payload)
