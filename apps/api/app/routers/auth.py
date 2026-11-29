import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import (
    AssistantMessage,
    AuditLog,
    Notification,
    Order,
    OrderMessage,
    Org,
    OtpCode,
    PushSubscription,
    RefreshToken,
    User,
)
from app.schemas.orgs import OrgOut
from app.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "udb_refresh"
COOKIE_PATH = "/api/auth"


class SendOtpIn(BaseModel):
    phone: str = Field(max_length=32)


class VerifyOtpIn(BaseModel):
    phone: str = Field(max_length=32)
    code: str = Field(min_length=6, max_length=6)


class UserOut(BaseModel):
    id: uuid.UUID
    phone: str
    locale: str


class TokenOut(BaseModel):
    access_token: str
    user: UserOut


def _set_refresh_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=s.refresh_token_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,
        path=COOKIE_PATH,
    )


def _user_out(u: User) -> UserOut:
    return UserOut(id=u.id, phone=u.phone, locale=u.locale)


def _http(e: auth.AuthError) -> HTTPException:
    return HTTPException(e.status, e.code)


@router.post("/otp/send", status_code=204)
async def send_otp(
    body: SendOtpIn, request: Request, db: AsyncSession = Depends(get_session)
) -> None:
    # shortcut: behind Cloud Run the IP comes from X-Forwarded-For and can be spoofed, so the
    # per-IP limit is best-effort; the per-phone limit is the real guard. Add Cloud Armor if abused.
    ip = request.client.host if request.client else None
    try:
        await auth.send_otp(db, body.phone, ip)
    except auth.AuthError as e:
        raise _http(e) from e


@router.post("/otp/verify")
async def verify_otp(
    body: VerifyOtpIn, response: Response, db: AsyncSession = Depends(get_session)
) -> TokenOut:
    try:
        user = await auth.verify_otp(db, body.phone, body.code)
    except auth.AuthError as e:
        raise _http(e) from e
    _set_refresh_cookie(response, await auth.issue_refresh_token(db, user.id))
    return TokenOut(access_token=auth.create_access_token(user.id), user=_user_out(user))


@router.post("/refresh")
async def refresh(
    response: Response,
    udb_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_session),
) -> TokenOut:
    if not udb_refresh:
        raise HTTPException(401, "invalid_token")
    try:
        user_id, new_token = await auth.rotate_refresh_token(db, udb_refresh)
    except auth.AuthError as e:
        response.delete_cookie(REFRESH_COOKIE, path=COOKIE_PATH)
        raise _http(e) from e
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(401, "invalid_token")
    _set_refresh_cookie(response, new_token)
    return TokenOut(access_token=auth.create_access_token(user.id), user=_user_out(user))


@router.post("/logout", status_code=204)
async def logout(
    response: Response,
    udb_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_session),
) -> None:
    if udb_refresh:
        await auth.revoke_refresh_family(db, udb_refresh)
    response.delete_cookie(REFRESH_COOKIE, path=COOKIE_PATH)


@router.get("/me")
async def me(user: User = Depends(current_user)) -> UserOut:
    return _user_out(user)


@router.get("/me/export")
async def export_me(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Everything stored about the caller as a person (PLAN Phase 9 privacy)."""

    async def rows(*cols: Any, where: Any) -> list[dict[str, Any]]:
        q = select(*cols).where(where).order_by(cols[-1])
        return [dict(r._mapping) for r in (await db.execute(q)).all()]

    org = await db.get(Org, user.org_id) if user.org_id else None
    return {
        "user": {
            "id": user.id,
            "phone": user.phone,
            "locale": user.locale,
            "role": user.role,
            "muted": user.muted,
            "created_at": user.created_at,
        },
        "org": OrgOut.model_validate(org).model_dump() if org else None,
        "orders_created": await rows(
            Order.id, Order.status, Order.created_at, where=Order.created_by == user.id
        ),
        "order_messages": await rows(
            OrderMessage.order_id,
            OrderMessage.body,
            OrderMessage.created_at,
            where=OrderMessage.user_id == user.id,
        ),
        "assistant_messages": await rows(
            AssistantMessage.role,
            AssistantMessage.content,
            AssistantMessage.created_at,
            where=AssistantMessage.user_id == user.id,
        ),
        "notifications": await rows(
            Notification.type,
            Notification.payload,
            Notification.created_at,
            where=Notification.user_id == user.id,
        ),
        "push_devices": await db.scalar(
            select(func.count()).where(PushSubscription.user_id == user.id)
        ),
    }


@router.delete("/me", status_code=204)
async def delete_me(
    response: Response, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> None:
    """Delete the caller's personal data. The org and its order history stay (business records),
    so the user row is anonymised instead of dropped: orders and messages still point at it."""
    for model in (RefreshToken, PushSubscription, Notification, AssistantMessage):
        await db.execute(delete(model).where(model.user_id == user.id))
    await db.execute(delete(OtpCode).where(OtpCode.phone == user.phone))
    db.add(AuditLog(actor_id=user.id, action="user.delete", entity_id=str(user.id), detail={}))
    # Frees the phone number so the person can sign up again later.
    user.phone = f"x{uuid.uuid4().hex[:15]}"
    user.org_id, user.role, user.muted = None, None, []
    user.deleted_at = datetime.now(UTC)
    await db.commit()
    response.delete_cookie(REFRESH_COOKIE, path=COOKIE_PATH)
