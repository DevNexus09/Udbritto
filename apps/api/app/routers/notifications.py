from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import Notification, PushSubscription, User
from app.pagination import Page, PageParams, page_params, paginate
from app.schemas.notifications import (
    CountOut,
    NotificationOut,
    PrefsIO,
    PushConfigOut,
    SubscriptionIn,
)
from app.services.notify import Lang, render

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(
    lang: Lang = "bn",
    p: PageParams = Depends(page_params),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> Page[NotificationOut]:
    got = await paginate(
        db, select(Notification).where(Notification.user_id == user.id), Notification, p
    )
    out = []
    for n in got.items:
        title, body, url = render(n.type, n.payload, lang)
        out.append(
            NotificationOut(
                id=n.id,
                type=n.type,
                title=title,
                body=body,
                url=url,
                read_at=n.read_at,
                created_at=n.created_at,
            )
        )
    return Page(items=out, next_cursor=got.next_cursor)


@router.get("/unread-count")
async def unread_count(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> CountOut:
    q = select(func.count()).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    return CountOut(count=await db.scalar(q) or 0)


@router.post("/{notification_id}/read", status_code=204)
async def mark_read(
    notification_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> Response:
    done = await db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user.id)
        .values(read_at=func.coalesce(Notification.read_at, datetime.now(UTC)))
    )
    if done.rowcount == 0:  # type: ignore[attr-defined]
        raise HTTPException(404, "not_found")
    await db.commit()
    return Response(status_code=204)


@router.post("/read-all", status_code=204)
async def mark_all_read(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> Response:
    await db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()
    return Response(status_code=204)


@router.get("/push-config")
async def push_config() -> PushConfigOut:
    return PushConfigOut(vapid_public_key=get_settings().vapid_public_key)


@router.post("/subscriptions", status_code=204)
async def subscribe(
    body: SubscriptionIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> Response:
    """Upsert by endpoint: a device moves to whoever subscribed on it last."""
    values = {"user_id": user.id, "p256dh": body.keys.p256dh, "auth": body.keys.auth}
    await db.execute(
        insert(PushSubscription)
        .values(endpoint=body.endpoint, **values)
        .on_conflict_do_update(index_elements=["endpoint"], set_=values)
    )
    await db.commit()
    return Response(status_code=204)


@router.get("/prefs")
async def get_prefs(user: User = Depends(current_user)) -> PrefsIO:
    return PrefsIO(muted=user.muted, email_fallback=user.email_fallback)


@router.put("/prefs")
async def set_prefs(
    body: PrefsIO, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> PrefsIO:
    user.muted = sorted(set(body.muted))
    user.email_fallback = body.email_fallback
    await db.commit()
    return PrefsIO(muted=user.muted, email_fallback=user.email_fallback)
