import uuid

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import User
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
