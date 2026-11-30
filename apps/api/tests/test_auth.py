"""Sessions: refresh-token rotation, reuse detection, logout, and phone normalisation.

Signup/login: test_login.py · passwords and lockout: test_passwords.py · email links:
test_email_verify.py, test_password_reset.py · profile phone: test_phone_otp.py ·
logout + push: test_logout.py · admins: test_admin_roles.py.
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RefreshToken
from app.services.auth import AuthError, normalize_phone
from tests.test_orgs import login

PHONE = "01712345678"
E164 = "+8801712345678"


@pytest.mark.parametrize(
    "raw",
    ["01712345678", "+8801712345678", "8801712345678", "017-1234 5678", "০১৭১২৩৪৫৬৭৮"],
)
def test_normalize_phone_accepts_bd_mobile(raw: str) -> None:
    assert normalize_phone(raw) == E164


@pytest.mark.parametrize("raw", ["0171234567", "01212345678", "+447700900000", "abc", ""])
def test_normalize_phone_rejects_others(raw: str) -> None:
    with pytest.raises(AuthError):
        normalize_phone(raw)


async def test_full_login_refresh_and_me(client: AsyncClient) -> None:
    h = await login(client, PHONE)
    r = await client.get("/api/auth/me", headers=h)
    assert r.status_code == 200
    assert r.json()["phone"] == E164

    old_refresh = client.cookies.get("udb_refresh")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 200
    assert r.json()["user"]["phone"] == E164
    new_refresh = client.cookies.get("udb_refresh")
    assert new_refresh and new_refresh != old_refresh


async def use_refresh(client: AsyncClient, token: str | None) -> tuple[int, str | None]:
    """Refresh with an explicit token; return (status, rotated token from the response)."""
    client.cookies.clear()
    client.cookies.set("udb_refresh", token or "")
    r = await client.post("/api/auth/refresh")
    client.cookies.clear()
    return r.status_code, r.cookies.get("udb_refresh")


async def test_concurrent_refresh_within_grace_keeps_session(client: AsyncClient) -> None:
    await login(client, PHONE)
    shared = client.cookies.get("udb_refresh")
    status, tab_a = await use_refresh(client, shared)
    assert status == 200
    # Second tab sends the same, just-rotated token.
    status, tab_b = await use_refresh(client, shared)
    assert status == 200
    assert (await use_refresh(client, tab_a))[0] == 200
    assert (await use_refresh(client, tab_b))[0] == 200


async def test_logout_then_reuse_within_grace_rejected(client: AsyncClient) -> None:
    await login(client, PHONE)
    old = client.cookies.get("udb_refresh")
    assert (await client.post("/api/auth/refresh")).status_code == 200
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await use_refresh(client, old))[0] == 401


async def test_reused_refresh_token_revokes_family(client: AsyncClient, db: AsyncSession) -> None:
    await login(client, PHONE)
    stolen = client.cookies.get("udb_refresh")
    assert (await client.post("/api/auth/refresh")).status_code == 200
    current = client.cookies.get("udb_refresh")
    # Move the rotation outside the grace window.
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.revoked_at.is_not(None))
        .values(revoked_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    await db.commit()

    assert (await use_refresh(client, stolen))[0] == 401
    # The legitimate, newer token is revoked too.
    assert (await use_refresh(client, current))[0] == 401


async def test_logout_revokes_refresh(client: AsyncClient) -> None:
    await login(client, PHONE)
    refresh = client.cookies.get("udb_refresh")
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await use_refresh(client, refresh))[0] == 401


async def test_me_requires_valid_token(client: AsyncClient) -> None:
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.get("/api/auth/me", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
