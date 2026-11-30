import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import (
    AssistantMessage,
    AuditLog,
    AuthToken,
    Notification,
    Order,
    OrderMessage,
    Org,
    PushSubscription,
    RefreshToken,
    User,
)
from app.ratelimit import Throttle, client_ip
from app.schemas.auth import (
    ChangePasswordIn,
    CodeIn,
    ForgotIn,
    LoginIn,
    LogoutIn,
    PhoneIn,
    ResetIn,
    SignupIn,
    TokenIn,
    TokenOut,
    UserOut,
)
from app.schemas.orgs import OrgOut
from app.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "udb_refresh"
COOKIE_PATH = "/api/auth"


LOGIN_THROTTLE = Throttle(limit=30, seconds=15 * 60)  # per IP, on top of per-account lockout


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


def _clear_refresh_cookie(resp: Response) -> None:
    # Browsers only drop a cookie when these attributes match the ones it was set with.
    s = get_settings()
    resp.delete_cookie(
        REFRESH_COOKIE,
        httponly=True,
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,
        path=COOKIE_PATH,
    )


def _user_out(u: User) -> UserOut:
    return UserOut(
        id=u.id,
        first_name=u.first_name,
        last_name=u.last_name,
        username=u.username,
        email=u.email,
        email_verified=u.email_verified_at is not None,
        phone=u.phone,
        phone_verified=u.phone_verified_at is not None,
        locale=u.locale,
    )


def _http(e: auth.AuthError) -> HTTPException:
    headers = {"Retry-After": str(e.retry_after)} if e.retry_after else None
    return HTTPException(e.status, e.code, headers=headers)


async def _session_out(db: AsyncSession, response: Response, user: User) -> TokenOut:
    _set_refresh_cookie(response, await auth.issue_refresh_token(db, user.id))
    return TokenOut(access_token=auth.create_access_token(user.id), user=_user_out(user))


@router.post("/signup", status_code=201)
async def signup(
    body: SignupIn, response: Response, db: AsyncSession = Depends(get_session)
) -> TokenOut:
    try:
        user = await auth.signup(
            db, body.first_name, body.last_name, body.username, body.email, body.password
        )
    except auth.AuthError as e:
        raise _http(e) from e
    out = await _session_out(db, response, user)
    await auth.send_verify_email(db, user)  # first of the hour: never over the limit
    return out


@router.post("/email/verify")
async def verify_email(body: TokenIn, db: AsyncSession = Depends(get_session)) -> None:
    try:
        await auth.verify_email(db, body.token)
    except auth.AuthError as e:
        raise _http(e) from e


@router.post("/email/resend", status_code=202)
async def resend_verify_email(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> None:
    if user.email_verified_at is not None:
        return
    try:
        await auth.send_verify_email(db, user)
    except auth.AuthError as e:
        raise _http(e) from e


@router.post("/password/forgot", status_code=202)
async def forgot_password(body: ForgotIn, db: AsyncSession = Depends(get_session)) -> None:
    await auth.forgot_password(db, body.email)


@router.post("/password/reset")
async def reset_password(body: ResetIn, db: AsyncSession = Depends(get_session)) -> None:
    try:
        await auth.reset_password(db, body.token, body.password)
    except auth.AuthError as e:
        raise _http(e) from e


@router.post("/password/change")
async def change_password(
    body: ChangePasswordIn,
    udb_refresh: str | None = Cookie(default=None),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> TokenOut:
    """Returns a fresh access token: the one used for this call dies with the old password."""
    try:
        await auth.change_password(db, user, body.current_password, body.new_password, udb_refresh)
    except auth.AuthError as e:
        raise _http(e) from e
    return TokenOut(access_token=auth.create_access_token(user.id), user=_user_out(user))


@router.post("/login")
async def login(
    body: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_session)
) -> TokenOut:
    if retry_after := LOGIN_THROTTLE.hit(client_ip(request.scope)):
        raise HTTPException(429, "too_many_requests", headers={"Retry-After": str(retry_after)})
    try:
        user = await auth.authenticate(db, body.login, body.password)
    except auth.AuthError as e:
        raise _http(e) from e
    return await _session_out(db, response, user)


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
        # A raised HTTPException drops `response`, so the clearing header rides on the error.
        cleared = Response()
        _clear_refresh_cookie(cleared)
        raise HTTPException(e.status, e.code, headers=dict(cleared.headers)) from e
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(401, "invalid_token")
    _set_refresh_cookie(response, new_token)
    return TokenOut(access_token=auth.create_access_token(user.id), user=_user_out(user))


@router.post("/logout", status_code=204)
async def logout(
    response: Response,
    body: LogoutIn | None = None,
    udb_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_session),
) -> None:
    user_id = await auth.revoke_refresh_family(db, udb_refresh) if udb_refresh else None
    if user_id and body and body.push_endpoint:  # this device stops getting the user's pushes
        await db.execute(
            delete(PushSubscription).where(
                PushSubscription.user_id == user_id,
                PushSubscription.endpoint == body.push_endpoint,
            )
        )
        await db.commit()
    _clear_refresh_cookie(response)


@router.get("/me")
async def me(user: User = Depends(current_user)) -> UserOut:
    return _user_out(user)


@router.post("/me/phone/otp/send", status_code=202)
async def send_phone_otp(
    body: PhoneIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> None:
    try:
        await auth.send_phone_otp(db, user, body.phone)
    except auth.AuthError as e:
        raise _http(e) from e


@router.post("/me/phone/otp/verify")
async def verify_phone_otp(
    body: CodeIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> UserOut:
    try:
        await auth.verify_phone_otp(db, user, body.code)
    except auth.AuthError as e:
        raise _http(e) from e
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
            "first_name": user.first_name,
            "last_name": user.last_name,
            "username": user.username,
            "email": user.email,
            "email_verified_at": user.email_verified_at,
            "phone": user.phone,
            "phone_verified_at": user.phone_verified_at,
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
    for model in (RefreshToken, AuthToken, PushSubscription, Notification, AssistantMessage):
        await db.execute(delete(model).where(model.user_id == user.id))
    db.add(AuditLog(actor_id=user.id, action="user.delete", entity_id=str(user.id), detail={}))
    # Scrub identity and free username/email/phone so the person can sign up again later.
    tag = f"x{uuid.uuid4().hex[:15]}"
    user.first_name, user.last_name, user.username = "", "", tag
    user.email, user.password_hash = f"{tag}@deleted.invalid", "!"
    user.phone, user.phone_verified_at, user.email_verified_at = None, None, None
    user.org_id, user.role, user.muted = None, None, []
    user.deleted_at = datetime.now(UTC)
    await db.commit()
    _clear_refresh_cookie(response)
