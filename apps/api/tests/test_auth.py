import re
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OtpCode, RefreshToken
from app.services.auth import AuthError, normalize_phone

PHONE = "01712345678"
E164 = "+8801712345678"


def last_code(sms: list[tuple[str, str]]) -> str:
    m = re.search(r"\d{6}", sms[-1][1])
    assert m
    return m.group(0)


async def login(client: AsyncClient, sms: list[tuple[str, str]]) -> str:
    r = await client.post("/api/auth/otp/send", json={"phone": PHONE})
    assert r.status_code == 204
    r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": last_code(sms)})
    assert r.status_code == 200, r.text
    token: str = r.json()["access_token"]
    return token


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


async def test_full_login_refresh_and_me(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    token = await login(client, sms)
    assert sms[0][0] == E164

    r = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["phone"] == E164

    old_refresh = client.cookies.get("udb_refresh")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 200
    new_refresh = client.cookies.get("udb_refresh")
    assert new_refresh and new_refresh != old_refresh


async def use_refresh(client: AsyncClient, token: str | None) -> tuple[int, str | None]:
    """Refresh with an explicit token; return (status, rotated token from the response)."""
    client.cookies.clear()
    client.cookies.set("udb_refresh", token or "")
    r = await client.post("/api/auth/refresh")
    client.cookies.clear()
    return r.status_code, r.cookies.get("udb_refresh")


async def test_concurrent_refresh_within_grace_keeps_session(
    client: AsyncClient, sms: list[tuple[str, str]]
) -> None:
    await login(client, sms)
    shared = client.cookies.get("udb_refresh")
    status, tab_a = await use_refresh(client, shared)
    assert status == 200
    # Second tab sends the same, just-rotated token.
    status, tab_b = await use_refresh(client, shared)
    assert status == 200
    assert (await use_refresh(client, tab_a))[0] == 200
    assert (await use_refresh(client, tab_b))[0] == 200


async def test_logout_then_reuse_within_grace_rejected(
    client: AsyncClient, sms: list[tuple[str, str]]
) -> None:
    await login(client, sms)
    old = client.cookies.get("udb_refresh")
    assert (await client.post("/api/auth/refresh")).status_code == 200
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await use_refresh(client, old))[0] == 401


async def test_reused_refresh_token_revokes_family(
    client: AsyncClient, sms: list[tuple[str, str]], db: AsyncSession
) -> None:
    await login(client, sms)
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

    client.cookies.clear()
    client.cookies.set("udb_refresh", stolen or "")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401

    # The legitimate, newer token is revoked too.
    client.cookies.clear()
    client.cookies.set("udb_refresh", current or "")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401


async def test_bangla_digit_code_accepted(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    await client.post("/api/auth/otp/send", json={"phone": PHONE})
    bn = last_code(sms).translate(str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯"))
    r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": bn})
    assert r.status_code == 200


async def test_wrong_code_attempts_lock_out(
    client: AsyncClient, sms: list[tuple[str, str]]
) -> None:
    await client.post("/api/auth/otp/send", json={"phone": PHONE})
    good = last_code(sms)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": bad})
        assert r.status_code == 400
    r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": good})
    assert r.status_code == 400


async def test_code_is_single_use(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    await login(client, sms)
    r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": last_code(sms)})
    assert r.status_code == 400


async def test_expired_code_rejected(
    client: AsyncClient, sms: list[tuple[str, str]], db: AsyncSession
) -> None:
    await client.post("/api/auth/otp/send", json={"phone": PHONE})
    await db.execute(update(OtpCode).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": last_code(sms)})
    assert r.status_code == 400


async def test_new_code_replaces_old(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    await client.post("/api/auth/otp/send", json={"phone": PHONE})
    first = last_code(sms)
    await client.post("/api/auth/otp/send", json={"phone": PHONE})
    if first != last_code(sms):
        r = await client.post("/api/auth/otp/verify", json={"phone": PHONE, "code": first})
        assert r.status_code == 400


async def test_send_rate_limited_per_phone(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    for _ in range(3):
        assert (await client.post("/api/auth/otp/send", json={"phone": PHONE})).status_code == 204
    r = await client.post("/api/auth/otp/send", json={"phone": PHONE})
    assert r.status_code == 429
    assert len(sms) == 3


async def test_invalid_phone_rejected(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    r = await client.post("/api/auth/otp/send", json={"phone": "12345"})
    assert r.status_code == 400
    assert not sms


async def test_logout_revokes_refresh(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    await login(client, sms)
    refresh = client.cookies.get("udb_refresh")
    assert (await client.post("/api/auth/logout")).status_code == 204
    client.cookies.clear()
    client.cookies.set("udb_refresh", refresh or "")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401


async def test_me_requires_valid_token(client: AsyncClient) -> None:
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.get("/api/auth/me", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
