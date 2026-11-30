import os
import subprocess
import sys
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import create_admin
from app.config import get_settings
from app.models import AuditLog, User
from app.services.auth import AuthError

PW = "correct horse battery"


async def _login(client: AsyncClient, login: str) -> dict[str, str]:
    r = await client.post("/api/auth/login", json={"login": login, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _member(client: AsyncClient, name: str) -> str:
    body = {
        "first_name": "M",
        "last_name": "N",
        "username": name,
        "email": f"{name}@example.com",
        "password": PW,
    }
    r = await client.post("/api/auth/signup", json=body)
    return str(r.json()["user"]["id"])


def test_cli_creates_working_admin_on_fresh_db() -> None:
    env = os.environ | {"DATABASE_URL": get_settings().database_url, "ENV": "test"}
    args = ["--username", "boss", "--email", "Boss@Example.com"]
    args += ["--first-name", "Ada", "--last-name", "Admin"]
    r = subprocess.run(  # noqa: S603 — fixed argv, our own module
        [sys.executable, "-m", "app.cli", "create-admin", *args],
        input=f"{PW}\n{PW}\n",
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
        env=env,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert "Admin 'boss' created." in r.stdout


async def test_cli_admin_can_use_admin_routes(client: AsyncClient) -> None:
    test_cli_creates_working_admin_on_fresh_db()
    h = await _login(client, "boss@example.com")
    me = (await client.get("/api/orgs/me", headers=h)).json()
    assert me["is_admin"] is True
    assert (await client.get("/api/admin/orgs", headers=h)).status_code == 200


async def test_create_admin_validates(db: AsyncSession) -> None:
    with pytest.raises(AuthError) as e:
        await create_admin(db, "boss", "boss@example.com", "A", "B", "1234567890")
    assert e.value.code == "password_weak"
    await create_admin(db, "boss", "boss@example.com", "A", "B", PW)
    user = await db.scalar(select(User).where(User.username == "boss"))
    assert user and user.is_admin and user.email_verified_at is not None


async def test_signup_never_makes_admins(client: AsyncClient) -> None:
    await _member(client, "sneaky")
    h = await _login(client, "sneaky")
    assert (await client.get("/api/admin/orgs", headers=h)).status_code == 403
    r = await client.post(
        "/api/admin/users/00000000-0000-0000-0000-000000000000/admin",
        json={"is_admin": True},
        headers=h,
    )
    assert r.status_code == 403


async def test_promote_demote_audited_and_last_admin_guard(
    client: AsyncClient, db: AsyncSession
) -> None:
    await create_admin(db, "boss", "boss@example.com", "A", "B", PW)
    boss = await _login(client, "boss")
    boss_id = str(await db.scalar(select(User.id).where(User.username == "boss")))
    member_id = await _member(client, "rahim")

    r = await client.post(
        f"/api/admin/users/{boss_id}/admin", json={"is_admin": False}, headers=boss
    )
    assert (r.status_code, r.json()["detail"]) == (409, "last_admin")

    url = f"/api/admin/users/{member_id}/admin"
    assert (await client.post(url, json={"is_admin": True}, headers=boss)).status_code == 204
    rahim = await _login(client, "rahim")
    assert (await client.get("/api/admin/orgs", headers=rahim)).status_code == 200

    # Two admins: the new one may demote the old one, but then can't demote themselves.
    r = await client.post(
        f"/api/admin/users/{boss_id}/admin", json={"is_admin": False}, headers=rahim
    )
    assert r.status_code == 204
    r = await client.post(url, json={"is_admin": False}, headers=rahim)
    assert (r.status_code, r.json()["detail"]) == (409, "last_admin")
    assert (await client.get("/api/admin/orgs", headers=boss)).status_code == 403

    r = await client.post(
        "/api/admin/users/00000000-0000-0000-0000-000000000000/admin",
        json={"is_admin": True},
        headers=rahim,
    )
    assert r.status_code == 404

    actions = (await db.scalars(select(AuditLog.action).order_by(AuditLog.id))).all()
    assert actions == ["user.admin", "user.admin", "user.unadmin"]
