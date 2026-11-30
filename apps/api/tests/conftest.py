import os
from collections.abc import AsyncIterator

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://localhost/udbritto_test")
os.environ["ENV"] = "test"
os.environ["EMAIL_BACKEND"] = "console"  # never send real mail from tests, whatever .env says

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.db import get_session
from app.main import app
from app.models import Base
from app.routers.fees import _impact_cache

# NullPool: no connections cached across pytest's event loops.
engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
TestSession = async_sessionmaker(engine, expire_on_commit=False)


async def _session() -> AsyncIterator[AsyncSession]:
    async with TestSession() as s:
        yield s


app.dependency_overrides[get_session] = _session


@pytest.fixture(scope="session", autouse=True)
async def _schema() -> AsyncIterator[None]:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _clean() -> None:
    async with engine.begin() as conn:
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    _impact_cache.clear()  # per-process cache of GET /impact


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    async with TestSession() as s:
        yield s


@pytest.fixture(autouse=True)
def _login_throttle() -> None:
    from app.routers.auth import LOGIN_THROTTLE

    LOGIN_THROTTLE.counts.clear()


@pytest.fixture
def sms(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []

    async def fake_send(phone: str, text: str) -> None:
        sent.append((phone, text))

    monkeypatch.setattr("app.services.auth.send_sms", fake_send)
    return sent


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
