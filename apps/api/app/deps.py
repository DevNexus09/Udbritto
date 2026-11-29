from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services.auth import AuthError, decode_access_token

_bearer = HTTPBearer(auto_error=False)


async def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_session),
) -> User:
    if creds is None:
        raise HTTPException(401, "not_authenticated")
    try:
        user_id = decode_access_token(creds.credentials)
    except AuthError as e:
        raise HTTPException(e.status, e.code) from e
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(401, "invalid_token")
    return user
