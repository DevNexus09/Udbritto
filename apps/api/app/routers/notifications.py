from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import Notification, PushSubscription, User
from app.schemas.notifications import NotificationOut, PrefsIO, PushConfigOut, SubscriptionIn
from app.services.notify import Lang, render

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(
    lang: Lang = "bn", user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[NotificationOut]:
    q = (
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(50)
    )
    out = []
    for n in (await db.scalars(q)).all():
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
    return out


@router.post("/read", status_code=204)
async def mark_read(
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
    return PrefsIO(muted=user.muted)


@router.put("/prefs")
async def set_prefs(
    body: PrefsIO, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> PrefsIO:
    user.muted = sorted(set(body.muted))
    await db.commit()
    return PrefsIO(muted=user.muted)
