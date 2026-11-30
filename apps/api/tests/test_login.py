from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import User
from app.routers.auth import LOGIN_THROTTLE

PW = "correct horse battery"
SIGNUP = {
    "first_name": " রহিম ",
    "last_name": "Uddin",
    "username": "Rahim.U",
    "email": "Rahim@Example.com",
    "password": PW,
}


async def test_signup_logs_in(client: AsyncClient) -> None:
    r = await client.post("/api/auth/signup", json=SIGNUP)
    assert r.status_code == 201
    user = r.json()["user"]
    assert (user["first_name"], user["username"], user["email"]) == (
        "রহিম",
        "rahim.u",
        "rahim@example.com",
    )
    assert user["email_verified"] is False
    assert "udb_refresh" in r.cookies
    me = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    )
    assert me.json()["username"] == "rahim.u"


async def test_signup_errors(client: AsyncClient) -> None:
    assert (await client.post("/api/auth/signup", json=SIGNUP)).status_code == 201
    cases = [
        ({"username": "RAHIM.u", "email": "other@example.com"}, 409, "username_taken"),
        ({"username": "other", "email": "rahim@EXAMPLE.com"}, 409, "email_taken"),
        ({"username": "ab"}, 422, "username_invalid"),
        ({"username": "bad name"}, 422, "username_invalid"),
        ({"username": "other", "email": "nope"}, 422, "email_invalid"),
        ({"username": "other", "email": "o@x.co", "password": "1234567890"}, 422, "password_weak"),
    ]
    for override, status, code in cases:
        r = await client.post("/api/auth/signup", json=SIGNUP | override)
        assert (r.status_code, r.json()["detail"]) == (status, code), override


async def test_login_by_username_or_email_and_identical_failures(client: AsyncClient) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)
    for login in ("rahim.u", "RAHIM@example.com"):
        r = await client.post("/api/auth/login", json={"login": login, "password": PW})
        assert r.status_code == 200 and r.json()["user"]["username"] == "rahim.u"
        assert "udb_refresh" in r.cookies

    unknown = await client.post("/api/auth/login", json={"login": "ghost", "password": PW})
    wrong = await client.post("/api/auth/login", json={"login": "rahim.u", "password": PW + "!"})
    assert (unknown.status_code, unknown.json()) == (wrong.status_code, wrong.json())
    assert wrong.json() == {"detail": "invalid_credentials"} and wrong.status_code == 401


async def test_locked_account_gets_423_with_retry_after(client: AsyncClient) -> None:
    await client.post("/api/auth/signup", json=SIGNUP)
    bad = {"login": "rahim.u", "password": "wrong wrong wrong"}
    for _ in range(5):
        await client.post("/api/auth/login", json=bad)
    r = await client.post("/api/auth/login", json={"login": "rahim.u", "password": PW})
    assert (r.status_code, r.json()["detail"]) == (423, "account_locked")
    assert 0 < int(r.headers["retry-after"]) <= 15 * 60 + 1


async def test_login_per_ip_throttle(client: AsyncClient) -> None:
    body = {"login": "ghost", "password": PW}
    LOGIN_THROTTLE.counts["127.0.0.1"] = 30
    r = await client.post("/api/auth/login", json=body)
    assert (r.status_code, r.json()["detail"]) == (429, "too_many_requests")
    assert int(r.headers["retry-after"]) > 0
    # A different client address has its own budget.
    r = await client.post("/api/auth/login", json=body, headers={"x-forwarded-for": "203.0.113.9"})
    assert r.status_code == 401


async def test_token_claims_and_password_change_revokes(
    client: AsyncClient, db: AsyncSession
) -> None:
    r = await client.post("/api/auth/signup", json=SIGNUP)
    token = r.json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    claims = jwt.decode(token, options={"verify_signature": False})
    assert (claims["iss"], claims["aud"]) == ("udbritto", "udbritto-api") and "iat" in claims
    assert (await client.get("/api/auth/me", headers=h)).status_code == 200

    # Same secret, wrong audience: rejected.
    s = get_settings()
    forged = jwt.encode(claims | {"aud": "other"}, s.jwt_secret, algorithm="HS256")
    r = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401

    later = datetime.now(UTC) + timedelta(seconds=5)
    await db.execute(update(User).values(password_changed_at=later))
    await db.commit()
    r = await client.get("/api/auth/me", headers=h)
    assert (r.status_code, r.json()["detail"]) == (401, "invalid_token")
