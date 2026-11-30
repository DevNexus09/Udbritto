import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import PushSubscription, User


async def _signup(client: AsyncClient, name: str) -> None:
    body = {
        "first_name": "R",
        "last_name": "U",
        "username": name,
        "email": f"{name}@example.com",
        "password": "correct horse battery",
    }
    assert (await client.post("/api/auth/signup", json=body)).status_code == 201


async def _subscribe(db: AsyncSession, username: str, endpoint: str) -> None:
    user_id = await db.scalar(select(User.id).where(User.username == username))
    db.add(PushSubscription(user_id=user_id, endpoint=endpoint, p256dh="k", auth="a"))
    await db.commit()


async def _endpoints(db: AsyncSession) -> set[str]:
    return set((await db.scalars(select(PushSubscription.endpoint))).all())


async def test_logout_removes_this_devices_push(client: AsyncClient, db: AsyncSession) -> None:
    await _signup(client, "other")
    await _subscribe(db, "other", "https://push.example/other")
    await _signup(client, "rahim")  # the client's cookie now belongs to rahim
    await _subscribe(db, "rahim", "https://push.example/phone")
    await _subscribe(db, "rahim", "https://push.example/laptop")

    # Someone else's endpoint is never touched, even if named.
    r = await client.post("/api/auth/logout", json={"push_endpoint": "https://push.example/other"})
    assert r.status_code == 204
    assert len(await _endpoints(db)) == 3

    await client.post(
        "/api/auth/login", json={"login": "rahim", "password": "correct horse battery"}
    )
    r = await client.post("/api/auth/logout", json={"push_endpoint": "https://push.example/phone"})
    assert r.status_code == 204
    assert await _endpoints(db) == {"https://push.example/other", "https://push.example/laptop"}


async def test_logout_without_body_still_works(client: AsyncClient) -> None:
    await _signup(client, "rahim")
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.post("/api/auth/refresh")).status_code == 401


@pytest.mark.parametrize("secure", [False, True])
async def test_cookie_cleared_with_same_flags(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, secure: bool
) -> None:
    monkeypatch.setattr(get_settings(), "cookie_secure", secure)
    monkeypatch.setattr(get_settings(), "cookie_samesite", "strict")
    await _signup(client, "rahim")
    token = client.cookies["udb_refresh"]

    def attrs(header: str) -> set[str]:
        parts = {p.strip().lower() for p in header.split(";")[1:]}
        return {p for p in parts if not p.startswith(("max-age", "expires"))}

    # Sent by hand: httpx won't send a Secure cookie to http://test.
    sent = {"cookie": f"udb_refresh={token}"}
    client.cookies.clear()
    r = await client.post("/api/auth/logout", headers=sent)
    expected = {"httponly", "path=/api/auth", "samesite=strict"} | ({"secure"} if secure else set())
    assert attrs(r.headers["set-cookie"]) == expected
    assert 'udb_refresh=""' in r.headers["set-cookie"]

    # A failed refresh (revoked token) clears the cookie too, despite returning an error.
    r = await client.post("/api/auth/refresh", headers=sent)
    assert r.status_code == 401
    assert attrs(r.headers["set-cookie"]) == expected
