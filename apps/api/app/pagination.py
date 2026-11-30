"""Cursor pagination, newest first (PLAN X5): `?cursor=&limit=` → `{items, next_cursor}`.
The cursor is the last row's (created_at, id), so inserts between pages never shift or repeat."""

import base64
from collections.abc import Callable
from datetime import datetime
from typing import Any

from fastapi import HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class PageParams(BaseModel):
    cursor: str | None = None
    limit: int = 30


def page_params(
    cursor: str | None = Query(None, max_length=200), limit: int = Query(30, ge=1, le=100)
) -> PageParams:
    return PageParams(cursor=cursor, limit=limit)


def _encode(at: datetime, id_: Any) -> str:
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{id_}".encode()).decode()


def _decode(cursor: str, model: Any) -> tuple[datetime, Any]:
    try:
        at, _, id_ = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        return datetime.fromisoformat(at), model.id.type.python_type(id_)
    except ValueError:
        raise HTTPException(400, "cursor_invalid") from None


def _apply(stmt: Any, model: Any, p: PageParams, at: str) -> Any:
    col = getattr(model, at)
    if p.cursor:
        stmt = stmt.where(tuple_(col, model.id) < tuple_(*_decode(p.cursor, model)))
    return stmt.order_by(col.desc(), model.id.desc()).limit(p.limit + 1)


def _page(rows: list[Any], p: PageParams, key: Callable[[Any], Any], at: str) -> Page[Any]:
    more = len(rows) > p.limit
    rows = rows[: p.limit]
    last = key(rows[-1]) if more else None
    return Page(items=rows, next_cursor=_encode(getattr(last, at), last.id) if last else None)


async def paginate(
    db: AsyncSession, stmt: Select[Any], model: Any, p: PageParams, at: str = "created_at"
) -> Page[Any]:
    """`stmt` selects `model` rows (with any filters); `model` needs `at` and id columns."""
    rows = list((await db.scalars(_apply(stmt, model, p, at))).all())
    return _page(rows, p, lambda r: r, at)


async def paginate_rows(
    db: AsyncSession, stmt: Any, model: Any, p: PageParams, at: str = "created_at"
) -> Page[Any]:
    """Like `paginate` for a multi-entity select whose first entity is `model`; items are rows."""
    rows = list((await db.execute(_apply(stmt, model, p, at))).all())
    return _page(rows, p, lambda r: r[0], at)


def offset_of(p: PageParams) -> int:
    """For lists sorted by something other than created_at (distance): the cursor is an offset.
    shortcut: rows can shift between pages as listings come and go; fine for a browse feed."""
    if not p.cursor:
        return 0
    try:
        n = int(base64.urlsafe_b64decode(p.cursor.encode()).decode())
    except ValueError:
        raise HTTPException(400, "cursor_invalid") from None
    if n < 0:
        raise HTTPException(400, "cursor_invalid")
    return n


def offset_page[T](rows: list[T], p: PageParams, offset: int) -> Page[T]:
    """`rows` fetched with `.offset(offset).limit(p.limit + 1)`."""
    more = len(rows) > p.limit
    nxt = base64.urlsafe_b64encode(str(offset + p.limit).encode()).decode() if more else None
    return Page(items=rows[: p.limit], next_cursor=nxt)
