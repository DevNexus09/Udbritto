from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthToken, RefreshToken, User

OLD, NEW = "correct horse battery", "purple monkey dishwasher"
SIGNUP = {
    "first_name": "Rahim",
    "last_name": "Uddin",
    "username": "rahim",
    "email": "rahim@example.com",
    "password": OLD,
}


@pytest.fixture
def emails(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def fake(to: str, template: str, params: dict[str, Any], lang: str = "bn") -> None:
        sent.append({"to": to, "template": template, **params})

    monkeypatch.setattr("app.services.auth.send_email", fake)
    return sent


def _resets(emails: list[dict[str, Any]]) -> list[str]:
    return [m["link"].split("token=", 1)[1] for m in emails if m["template"] == "password_reset"]


async def _login(client: AsyncClient, password: str = OLD) -> AsyncClient:
    """A separate client = a separate device with its own refresh cookie."""
    r = await client.post("/api/auth/login", json={"login": "rahim", "password": password})
    assert r.status_code == 200, r.text
    client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return client


async def _live_families(db: AsyncSession) -> set[Any]:
    q = select(RefreshToken.family_id).where(RefreshToken.revoked_at.is_(None))
    return set((await db.scalars(q)).all())


async def test_forgot_is_always_202(client: AsyncClient, emails: list[dict[str, Any]]) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)
    for email in ("ghost@example.com", "not an email", " RAHIM@example.com "):
        r = await client.post("/api/auth/password/forgot", json={"email": email})
        assert r.status_code == 202
    assert len(_resets(emails)) == 1
    assert emails[-1]["link"].startswith("http://localhost:5173/reset?token=")
    # Over the hourly limit: still 202, just no more mail.
    for _ in range(4):
        r = await client.post("/api/auth/password/forgot", json={"email": "rahim@example.com"})
        assert r.status_code == 202
    assert len(_resets(emails)) == 3


async def test_reset_revokes_every_session(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    signup = await client.post("/api/auth/signup", json=SIGNUP)
    old_access = {"Authorization": f"Bearer {signup.json()['access_token']}"}
    await client.post("/api/auth/login", json={"login": "rahim", "password": OLD})
    assert len(await _live_families(db)) == 2

    await client.post("/api/auth/password/forgot", json={"email": "rahim@example.com"})
    token = _resets(emails)[0]
    r = await client.post("/api/auth/password/reset", json={"token": token, "password": "rahim"})
    assert (r.status_code, r.json()["detail"]) == (422, "password_weak")

    r = await client.post("/api/auth/password/reset", json={"token": token, "password": NEW})
    assert r.status_code == 200
    assert await _live_families(db) == set()
    assert (await client.get("/api/auth/me", headers=old_access)).status_code == 401
    assert (await client.post("/api/auth/refresh")).status_code == 401

    bad = await client.post("/api/auth/login", json={"login": "rahim", "password": OLD})
    assert bad.status_code == 401
    me = (await (await _login(client, NEW)).get("/api/auth/me")).json()
    assert me["email_verified"] is True  # the reset link proved the address

    r = await client.post("/api/auth/password/reset", json={"token": token, "password": NEW})
    assert (r.status_code, r.json()["detail"]) == (400, "token_invalid")


async def test_reset_token_expires(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)
    await client.post("/api/auth/password/forgot", json={"email": "rahim@example.com"})
    await db.execute(
        update(AuthToken)
        .where(AuthToken.purpose == "password_reset")
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db.commit()
    r = await client.post(
        "/api/auth/password/reset", json={"token": _resets(emails)[0], "password": NEW}
    )
    assert (r.status_code, r.json()["detail"]) == (410, "token_expired")


async def test_reset_unlocks_account(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)
    await db.execute(update(User).values(locked_until=datetime.now(UTC) + timedelta(hours=1)))
    await db.commit()
    await client.post("/api/auth/password/forgot", json={"email": "rahim@example.com"})
    r = await client.post(
        "/api/auth/password/reset", json={"token": _resets(emails)[0], "password": NEW}
    )
    assert r.status_code == 200
    await _login(client, NEW)


async def test_change_password_keeps_only_this_session(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)  # device 1 (this client)
    me = await _login(client)  # replaces device 1's cookie with a new family
    async with AsyncClient(transport=client._transport, base_url="http://test") as other:
        await _login(other)  # device 2
        assert len(await _live_families(db)) == 3

        wrong = {"current_password": "nope nope nope", "new_password": NEW}
        r = await me.post("/api/auth/password/change", json=wrong)
        assert (r.status_code, r.json()["detail"]) == (401, "invalid_credentials")
        weak = {"current_password": OLD, "new_password": "1234567890"}
        r = await me.post("/api/auth/password/change", json=weak)
        assert (r.status_code, r.json()["detail"]) == (422, "password_weak")

        old_header = me.headers["Authorization"]
        r = await me.post(
            "/api/auth/password/change", json={"current_password": OLD, "new_password": NEW}
        )
        assert r.status_code == 200
        assert len(await _live_families(db)) == 1  # only this device's family

        fresh = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert (await me.get("/api/auth/me", headers=fresh)).status_code == 200
        r = await me.get("/api/auth/me", headers={"Authorization": old_header})
        assert r.status_code == 401
        assert (await me.post("/api/auth/refresh")).status_code == 200
        assert (await other.post("/api/auth/refresh")).status_code == 401
