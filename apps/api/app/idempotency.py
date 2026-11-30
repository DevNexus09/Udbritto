"""Idempotency-Key for create endpoints (PLAN X3): a retried POST with the same key gets the stored
response instead of creating a second row.

Usage inside an endpoint, all in one transaction:
    if (stored := await replay(db, user.id, key)) is not None:
        return stored
    ... do the write ...
    remember(db, user.id, key, 201, out)
    await db.commit()
"""

import uuid
from typing import Any

from fastapi import Header, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IdempotencyKey

KEEP_HOURS = 24


def idempotency_key(idempotency_key: str | None = Header(default=None)) -> str | None:
    """Dependency: the optional Idempotency-Key header, which must be a UUID."""
    if idempotency_key is None:
        return None
    try:
        return str(uuid.UUID(idempotency_key))
    except ValueError:
        raise HTTPException(400, "idempotency_key_invalid") from None


async def replay(db: AsyncSession, user_id: uuid.UUID, key: str | None) -> JSONResponse | None:
    if key is None:
        return None
    # Serialize same-key requests until this transaction ends, so a parallel retry waits and
    # then sees the first one's stored response instead of writing twice.
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"{user_id}:{key}"))))
    row = await db.get(IdempotencyKey, (user_id, key), populate_existing=True)
    return JSONResponse(row.body, status_code=row.status_code) if row else None


def remember(db: AsyncSession, user_id: uuid.UUID, key: str | None, status: int, out: Any) -> None:
    if key is not None:
        db.add(
            IdempotencyKey(user_id=user_id, key=key, status_code=status, body=jsonable_encoder(out))
        )
