from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Org, User
from app.services.auth import AuthError, decode_access_token

_bearer = HTTPBearer(auto_error=False)


async def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_session),
) -> User:
    if creds is None:
        raise HTTPException(401, "not_authenticated")
    try:
        user_id, iat = decode_access_token(creds.credentials)
    except AuthError as e:
        raise HTTPException(e.status, e.code) from e
    user = await db.get(User, user_id)
    if user is None or user.deleted_at is not None:  # a deleted account's live token dies too
        raise HTTPException(401, "invalid_token")
    if user.suspended_at is not None:
        raise HTTPException(403, "account_suspended")
    # Tokens issued before a password change die.
    if iat < user.password_changed_at.timestamp():
        raise HTTPException(401, "invalid_token")
    return user


def is_admin(user: User) -> bool:
    return user.is_admin


async def admin_user(user: User = Depends(current_user)) -> User:
    if not is_admin(user):
        raise HTTPException(403, "forbidden")
    return user


async def verified_user(user: User = Depends(current_user)) -> User:
    """Unverified emails can log in and browse, but not create an org, list, or order."""
    if user.email_verified_at is None:
        raise HTTPException(403, "email_unverified")
    return user


async def trading_org(
    user: User = Depends(verified_user), db: AsyncSession = Depends(get_session)
) -> Org:
    """The caller's org, only if approved. Every listing/order write must depend on this."""
    org = await db.get(Org, user.org_id) if user.org_id else None
    if org is None or org.verification_status != "approved":
        raise HTTPException(403, "org_not_verified")
    return org
