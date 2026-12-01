"""In-app bell, web push and email fallback (PLAN Phase 7, N1-N5).

`enqueue` writes the bell rows and their deliveries (`notify_outbox`) in the caller's transaction,
so a committed change always has its notifications. After commit, `send_queued` tries to deliver
them at once; whatever fails is retried by the notify-drain job. Nothing here fails a request.
"""

import asyncio
import json
import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, get_args

from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Listing, Need, Notification, NotifyOutbox, Org, PushSubscription, User
from app.services.effects import after_commit
from app.services.email import send_email
from app.services.matching import match
from app.services.needs import to_offer, to_spec
from app.services.relief import active_zones, covering, scale
from app.services.transport import load_rates, near

log = logging.getLogger(__name__)

NotificationType = Literal[
    "order_requested",
    "order_accepted",
    "order_declined",
    "order_cancelled",
    "transport_proposed",
    "transport_agreed",
    "order_ready",
    "order_picked_up",
    "order_completed",
    "order_disputed",
    "order_resolved",
    "order_expired",
    "order_no_show",
    "order_message",
    "rating_request",
    "listing_removed",
    "deadline_soon",
    "need_match",
    "need_fulfilled",
    "verification",
    "invoice_ready",
    "listing_reminder",
    "event_announced",
    "event_cancelled",
    "event_posted",
]
TYPES: tuple[str, ...] = get_args(NotificationType)
Lang = Literal["bn", "en"]

# type -> lang -> (title, body). Bodies are format templates over the payload; params per type:
# order_*/transport_*: org (the acting org, empty for system changes), title, order_id
# deadline_soon: title, order_id · need_match: org, title, kind · need_fulfilled: what
# verification: status · invoice_ready: month, fee · listing_reminder: title, template_id
# event_announced: org, title, when (Dhaka, formatted) · event_cancelled/event_posted: org, title
TEXT: dict[str, dict[str, tuple[str, str]]] = {
    "order_requested": {
        "bn": ("নতুন অনুরোধ", '{org} আপনার "{title}" চেয়েছে'),
        "en": ("New request", '{org} requested "{title}"'),
    },
    "order_accepted": {
        "bn": ("অনুরোধ গৃহীত", '{org} "{title}" দিতে রাজি হয়েছে'),
        "en": ("Request accepted", '{org} accepted your request for "{title}"'),
    },
    "order_declined": {
        "bn": ("অনুরোধ নাকচ", '{org} "{title}"-এর অনুরোধ নাকচ করেছে'),
        "en": ("Request declined", '{org} declined your request for "{title}"'),
    },
    "order_cancelled": {
        "bn": ("অর্ডার বাতিল", '"{title}" অর্ডারটি বাতিল হয়েছে'),
        "en": ("Order cancelled", 'The order for "{title}" was cancelled'),
    },
    "transport_proposed": {
        "bn": ("পরিবহনের প্রস্তাব", '{org} "{title}"-এর জন্য পরিবহনের প্রস্তাব দিয়েছে'),
        "en": ("Transport proposed", '{org} proposed transport for "{title}"'),
    },
    "transport_agreed": {
        "bn": ("পরিবহন ঠিক হয়েছে", '{org} "{title}"-এর পরিবহন প্রস্তাবে রাজি হয়েছে'),
        "en": ("Transport agreed", '{org} agreed to the transport for "{title}"'),
    },
    "order_ready": {
        "bn": ("নেওয়ার জন্য প্রস্তুত", '"{title}" নেওয়ার জন্য প্রস্তুত'),
        "en": ("Ready for pickup", '"{title}" is ready for pickup'),
    },
    "order_picked_up": {
        "bn": ("নেওয়া হয়েছে", '"{title}" নেওয়া হয়েছে'),
        "en": ("Picked up", '"{title}" was picked up'),
    },
    "order_completed": {
        "bn": ("অর্ডার সম্পন্ন", '"{title}" পৌঁছেছে, অর্ডার সম্পন্ন'),
        "en": ("Order completed", '"{title}" arrived; the order is complete'),
    },
    "order_disputed": {
        "bn": ("সমস্যা জানানো হয়েছে", '"{title}" নিয়ে সমস্যা জানানো হয়েছে, অ্যাডমিন দেখবেন'),
        "en": ("Problem reported", 'A problem was reported with "{title}"; an admin will review'),
    },
    "order_resolved": {
        "bn": ("সমস্যার সমাধান", '"{title}"-এর সমস্যার সমাধান হয়েছে'),
        "en": ("Dispute resolved", 'The dispute over "{title}" was resolved'),
    },
    "order_expired": {
        "bn": ("অনুরোধের সময় শেষ", '"{title}"-এর অনুরোধ সময়মতো গৃহীত হয়নি'),
        "en": ("Request expired", 'The request for "{title}" was not accepted in time'),
    },
    "order_no_show": {
        "bn": ("খাবার নেওয়া হয়নি", '"{title}" সময়মতো নেওয়া হয়নি'),
        "en": ("Not picked up", '"{title}" was not picked up in time'),
    },
    "order_message": {
        "bn": ("নতুন বার্তা", '{org}: "{title}" নিয়ে বার্তা'),
        "en": ("New message", '{org} sent a message about "{title}"'),
    },
    "rating_request": {
        "bn": ("রেটিং দিন", '"{title}" অর্ডারটি কেমন ছিল? রেটিং দিন'),
        "en": ("Rate this order", 'How did "{title}" go? Leave a rating'),
    },
    "listing_removed": {
        "bn": ("অফার সরানো হয়েছে", 'অ্যাডমিন "{title}" সরিয়ে দিয়েছেন: {reason}'),
        "en": ("Offer removed", 'An admin removed "{title}": {reason}'),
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
    "invoice_ready": {
        "bn": ("মাসিক ইনভয়েস", "{month} মাসের ফি ৳{fee}। ইনভয়েস পাতায় দেখুন"),
        "en": ("Monthly invoice", "Your fee for {month} is ৳{fee}. See the Invoices page"),
    },
    "listing_reminder": {
        "bn": ("নিয়মিত অফার দেওয়ার সময়", '"{title}" আজ পোস্ট করবেন?'),
        "en": ("Time for your regular offer", 'Post "{title}" today?'),
    },
    "event_announced": {
        "bn": ("আসন্ন বড় অফার", '{org}: "{title}", {when}'),
        "en": ("Upcoming large offer", '{org}: "{title}", {when}'),
    },
    "event_cancelled": {
        "bn": ("অনুষ্ঠানের অফার বাতিল", '"{title}"'),
        "en": ("Event offer cancelled", '"{title}"'),
    },
    "event_posted": {
        "bn": ("অনুষ্ঠানের খাবার এখন পাওয়া যাচ্ছে", '{org}: "{title}"'),
        "en": ("Event food is ready", '{org}: "{title}"'),
    },
}
GENERIC = {"bn": ("উদ্বৃত্ত", ""), "en": ("Udbritto", "")}
VERIFY: dict[str, dict[str, str]] = {
    "approved": {"bn": "আপনার প্রতিষ্ঠান অনুমোদিত হয়েছে", "en": "Your organisation is approved"},
    "rejected": {"bn": "আবেদন বাতিল হয়েছে, কারণ দেখুন", "en": "Application rejected, see why"},
    "suspended": {"bn": "আপনার প্রতিষ্ঠান স্থগিত", "en": "Your organisation is suspended"},
}

# Emailed when the user has no working push subscription (and hasn't opted out or muted it).
EMAIL_FALLBACK = {
    "order_requested",
    "order_accepted",
    "order_ready",
    "order_cancelled",
    "order_no_show",
    "verification",
}
ALWAYS_EMAIL = {"invoice_ready"}
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
MAX_ATTEMPTS = len(BACKOFF) + 1


class _Blank(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return "…"


def render(type_: str, payload: dict[str, Any], lang: str) -> tuple[str, str, str]:
    """(title, body, in-app url) for one notification. Never raises: a missing param shows as …,
    an unknown type as the app name."""
    lang = "en" if lang == "en" else "bn"
    title, body = TEXT.get(type_, GENERIC)[lang]
    params = _Blank(payload)
    if "status" in params:
        params["status"] = VERIFY.get(params["status"], {}).get(lang, params["status"])
    try:
        body = body.format_map(params)
    except (ValueError, IndexError, AttributeError):
        title, body = GENERIC[lang]
    if "order_id" in payload:
        url = f"/orders/{payload['order_id']}"
    elif type_ in ("need_match", "need_fulfilled"):
        url = "/needs"
    elif type_ == "invoice_ready":
        url = "/invoices"
    elif type_.startswith("event_"):
        url = "/browse"
    elif "template_id" in payload:
        url = f"/listings/new?template={payload['template_id']}"
    else:
        url = "/"
    return title, body, url


async def enqueue(
    db: AsyncSession,
    org_ids: list[uuid.UUID],
    type_: str,
    payload: dict[str, Any],
    user_ids: list[uuid.UUID] | None = None,
) -> None:
    """Bell rows for every member of `org_ids` (and `user_ids`), plus their push/email
    deliveries. The caller commits, then calls `send_queued`."""
    who = [User.org_id.in_(org_ids)] + ([User.id.in_(user_ids)] if user_ids else [])
    users = list((await db.scalars(select(User).where(or_(*who), User.deleted_at.is_(None)))).all())
    if not users:
        return
    notes = {u.id: Notification(user_id=u.id, type=type_, payload=payload) for u in users}
    db.add_all(notes.values())
    await db.flush()
    live = [u for u in users if type_ not in u.muted]
    pushable: set[uuid.UUID] = set()
    if get_settings().vapid_private_key and live:
        q = select(PushSubscription.user_id).where(PushSubscription.user_id.in_(u.id for u in live))
        pushable = set((await db.scalars(q)).all())
    emailed = await _emailed(db, type_, payload)
    rows = []
    for u in live:
        n = notes[u.id].id
        if u.id in pushable:
            rows.append(NotifyOutbox(user_id=u.id, notification_id=n, channel="push"))
        email = type_ in ALWAYS_EMAIL or (
            type_ in EMAIL_FALLBACK and u.email_fallback and u.id not in pushable
        )
        if email and u.id not in emailed:
            rows.append(NotifyOutbox(user_id=u.id, notification_id=n, channel="email"))
    db.add_all(rows)
    await db.flush()
    db.info.setdefault("outbox", []).extend(r.id for r in rows)


async def _emailed(db: AsyncSession, type_: str, payload: dict[str, Any]) -> set[uuid.UUID]:
    """Users already emailed this type for this order (one email per order per type)."""
    if "order_id" not in payload:
        return set()
    q = (
        select(NotifyOutbox.user_id)
        .join(Notification, Notification.id == NotifyOutbox.notification_id)
        .where(
            NotifyOutbox.channel == "email",
            Notification.type == type_,
            Notification.payload["order_id"].astext == str(payload["order_id"]),
        )
    )
    return set((await db.scalars(q)).all())


async def send_queued(db: AsyncSession) -> None:
    """After commit: try the deliveries this session enqueued. Failures wait for notify-drain."""
    ids = db.info.pop("outbox", [])
    if ids:
        await after_commit(deliver(db, ids))


async def notify(
    db: AsyncSession,
    org_ids: list[uuid.UUID],
    type_: str,
    payload: dict[str, Any],
    user_ids: list[uuid.UUID] | None = None,
) -> None:
    """For callers whose own change is already committed: enqueue, commit, deliver."""
    await enqueue(db, org_ids, type_, payload, user_ids)
    await db.commit()
    await send_queued(db)


class PushFailed(Exception):
    pass


def _send(sub: PushSubscription, data: str) -> str:
    """Blocking push to one device: "ok", "gone" (unsubscribed) or "error". Never raises."""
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
        code = e.response.status_code if e.response is not None else None
        if code in (404, 410):
            return "gone"
        log.warning("push failed: %s", code)
        return "error"
    except Exception as e:  # noqa: BLE001 — bad keys (ValueError), network, ...: retried later
        log.warning("push failed: %s", type(e).__name__)
        return "error"
    return "ok"


async def _push(db: AsyncSession, user: User, note: Notification) -> bool:
    """Push to every device of `user`. False when they have none left; raises PushFailed to
    retry when no device took it."""
    subs = (
        await db.scalars(select(PushSubscription).where(PushSubscription.user_id == user.id))
    ).all()
    title, body, url = render(note.type, note.payload, user.locale)
    data = json.dumps({"title": title, "body": body, "url": url, "tag": note.type})
    results = await asyncio.gather(*(asyncio.to_thread(_send, s, data) for s in subs))
    gone = [s.id for s, r in zip(subs, results, strict=True) if r == "gone"]
    if gone:  # the browser unsubscribed or the user cleared site data
        await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
    if "ok" in results:
        return True
    if "error" in results:
        raise PushFailed()
    return False


async def _email(user: User, note: Notification) -> None:
    title, body, url = render(note.type, note.payload, user.locale)
    lang: Lang = "en" if user.locale == "en" else "bn"
    link = get_settings().web_url.rstrip("/") + url
    await send_email(user.email, "notification", {"title": title, "body": body, "link": link}, lang)


async def deliver(db: AsyncSession, ids: list[int] | None = None, limit: int = 200) -> int:
    """Send outbox rows: the given ids, or (ids=None, the drain job) every due row. Failures are
    retried with backoff (1, 5, 15 min), then given up. Commits. Returns rows sent."""
    now = datetime.now(UTC)
    q = (
        select(NotifyOutbox, Notification, User)
        .join(Notification, Notification.id == NotifyOutbox.notification_id)
        .join(User, User.id == NotifyOutbox.user_id)
        .where(NotifyOutbox.sent_at.is_(None), NotifyOutbox.attempts < MAX_ATTEMPTS)
        .order_by(NotifyOutbox.id)
        .with_for_update(of=NotifyOutbox, skip_locked=True)  # overlapping drains skip each other
    )
    q = (
        q.where(NotifyOutbox.id.in_(ids))
        if ids is not None
        else q.where(NotifyOutbox.next_attempt_at <= now).limit(limit)
    )
    sent = 0
    for box, note, user in (await db.execute(q)).all():
        try:
            if box.channel == "email":
                await _email(user, note)
            elif not await _push(db, user, note):
                box.last_error = "no_subscription"
                fallback = note.type in EMAIL_FALLBACK and user.email_fallback
                if fallback and user.id not in await _emailed(db, note.type, note.payload):
                    db.add(NotifyOutbox(user_id=user.id, notification_id=note.id, channel="email"))
            box.sent_at = now
            sent += 1
        except Exception as e:  # noqa: BLE001 — recorded and retried, never raised
            box.attempts += 1
            box.last_error = type(e).__name__[:200]
            box.next_attempt_at = now + BACKOFF[min(box.attempts, len(BACKOFF)) - 1]
            log.warning("delivery %s failed (attempt %s): %s", box.id, box.attempts, box.last_error)
    await db.commit()
    return sent


ALERT_EVERY = timedelta(minutes=30)  # at most one need_match alert per need


async def alert_needs(db: AsyncSession, listing: Listing, donor: Org) -> None:
    """New listing -> open needs nearby that it fills, alone or with one other listing as a
    split pickup (PLAN M5). Throttled per need."""
    now = datetime.now(UTC)
    zones = await active_zones(db, now)
    # Needs inside a relief zone reach twice as far, so fetch candidates that wide when any is on.
    radius = scale(get_settings().match_radius_km, bool(zones))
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
        spec = to_spec(need, o)
        if zones:
            spec = replace(
                spec, radius_km=scale(spec.radius_km, bool(covering(zones, o.lat, o.lng)))
            )
        for m in match(spec, [offer, *others], rates, now):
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
    for kind, ids in hits.items():
        if orgs := {owner[i] for i in ids & claimed}:
            payload = {"org": donor.name_bn, "title": listing.title_bn, "kind": kind}
            await enqueue(db, list(orgs), "need_match", payload)
    await db.commit()
    await send_queued(db)
