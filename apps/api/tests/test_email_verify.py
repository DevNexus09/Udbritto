from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthToken, Org, User

SIGNUP = {
    "first_name": "Rahim",
    "last_name": "Uddin",
    "username": "rahim",
    "email": "rahim@example.com",
    "password": "correct horse battery",
}
ORG = {
    "type": "restaurant",
    "name_bn": "রহিম হোটেল",
    "lat": 23.8,
    "lng": 90.4,
    "address": "Mirpur 10, Dhaka",
}


@pytest.fixture
def emails(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def fake(to: str, template: str, params: dict[str, Any], lang: str = "bn") -> None:
        sent.append({"to": to, "template": template, "lang": lang, **params})

    monkeypatch.setattr("app.services.auth.send_email", fake)
    return sent


def _token(mail: dict[str, Any]) -> str:
    return str(mail["link"]).split("token=", 1)[1]


async def _signup(client: AsyncClient) -> dict[str, str]:
    r = await client.post("/api/auth/signup", json=SIGNUP)
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_signup_sends_link_and_verify_works_once(
    client: AsyncClient, emails: list[dict[str, Any]]
) -> None:
    h = await _signup(client)
    assert len(emails) == 1
    mail = emails[0]
    assert (mail["to"], mail["template"], mail["name"]) == (
        "rahim@example.com",
        "verify_email",
        "Rahim",
    )
    assert mail["link"].startswith("http://localhost:5173/verify?token=")

    r = await client.post("/api/auth/email/verify", json={"token": _token(mail)})
    assert r.status_code == 200
    assert (await client.get("/api/auth/me", headers=h)).json()["email_verified"] is True

    r = await client.post("/api/auth/email/verify", json={"token": _token(mail)})
    assert (r.status_code, r.json()["detail"]) == (400, "token_invalid")
    r = await client.post("/api/auth/email/verify", json={"token": "nope"})
    assert (r.status_code, r.json()["detail"]) == (400, "token_invalid")


async def test_expired_and_superseded_tokens(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    h = await _signup(client)
    assert (await client.post("/api/auth/email/resend", headers=h)).status_code == 202
    first, second = _token(emails[0]), _token(emails[1])

    r = await client.post("/api/auth/email/verify", json={"token": first})
    assert (r.status_code, r.json()["detail"]) == (400, "token_invalid")  # replaced by resend

    await db.execute(update(AuthToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    r = await client.post("/api/auth/email/verify", json={"token": second})
    assert (r.status_code, r.json()["detail"]) == (410, "token_expired")


async def test_resend_limit_and_noop_when_verified(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    h = await _signup(client)  # signup's email counts toward 3/hour
    codes = [(await client.post("/api/auth/email/resend", headers=h)).status_code for _ in range(3)]
    assert codes == [202, 202, 429]
    assert len(emails) == 3

    await db.execute(update(User).values(email_verified_at=datetime.now(UTC)))
    await db.commit()
    assert (await client.post("/api/auth/email/resend", headers=h)).status_code == 202
    assert len(emails) == 3


async def test_unverified_cannot_create_org_list_or_order(
    client: AsyncClient, db: AsyncSession, emails: list[dict[str, Any]]
) -> None:
    h = await _signup(client)
    r = await client.post("/api/orgs", json=ORG, headers=h)
    assert (r.status_code, r.json()["detail"]) == (403, "email_unverified")

    # Even with an approved org, listing and ordering stay blocked until the email is verified.
    org = Org(**ORG, verification_status="approved")
    db.add(org)
    await db.flush()
    await db.execute(update(User).values(org_id=org.id, role="manager"))
    await db.commit()
    for path in ("/api/listings", "/api/orders", "/api/orders/group"):
        r = await client.post(path, json={}, headers=h)
        assert (r.status_code, r.json()["detail"]) == (403, "email_unverified"), path

    r = await client.post("/api/auth/email/verify", json={"token": _token(emails[0])})
    assert r.status_code == 200
    r = await client.post("/api/listings", json={}, headers=h)
    assert r.status_code == 422  # past the gate, now only the empty body is wrong
