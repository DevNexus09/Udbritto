import re

from httpx import AsyncClient

PW = "correct horse battery"


async def _user(client: AsyncClient, name: str) -> dict[str, str]:
    body = {
        "first_name": "R",
        "last_name": "U",
        "username": name,
        "email": f"{name}@example.com",
        "password": PW,
    }
    r = await client.post("/api/auth/signup", json=body)
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _code(sms: list[tuple[str, str]]) -> str:
    m = re.search(r"\d{6}", sms[-1][1])
    assert m
    return m.group()


async def _send(client: AsyncClient, h: dict[str, str], phone: str) -> int:
    r = await client.post("/api/auth/me/phone/otp/send", json={"phone": phone}, headers=h)
    return r.status_code


async def _verify(client: AsyncClient, h: dict[str, str], code: str) -> tuple[int, str]:
    r = await client.post("/api/auth/me/phone/otp/verify", json={"code": code}, headers=h)
    return r.status_code, r.json().get("detail", "") if r.status_code != 200 else ""


async def test_verify_sets_phone(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    h = await _user(client, "rahim")
    assert await _send(client, h, "০১৭১২-৩৪৫৬৭৮") == 202  # Bangla digits and dashes accepted
    assert sms[-1][0] == "+8801712345678"
    wrong = "000000" if _code(sms) != "000000" else "111111"
    assert await _verify(client, h, wrong) == (400, "invalid_code")

    r = await client.post("/api/auth/me/phone/otp/verify", json={"code": _code(sms)}, headers=h)
    assert r.status_code == 200
    assert (r.json()["phone"], r.json()["phone_verified"]) == ("+8801712345678", True)
    assert await _verify(client, h, _code(sms)) == (400, "invalid_code")  # single use


async def test_phone_taken(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    a, b = await _user(client, "rahim"), await _user(client, "karim")
    # Both start verifying the same number; the first to finish wins.
    assert await _send(client, a, "01712345678") == 202
    code_a = _code(sms)
    assert await _send(client, b, "01712345678") == 202
    code_b = _code(sms)
    assert (await _verify(client, a, code_a))[0] == 200
    assert await _verify(client, b, code_b) == (409, "phone_taken")
    r = await client.post("/api/auth/me/phone/otp/send", json={"phone": "01712345678"}, headers=b)
    assert (r.status_code, r.json()["detail"]) == (409, "phone_taken")


async def test_limits(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    h = await _user(client, "rahim")
    r = await client.post("/api/auth/me/phone/otp/send", json={"phone": "12345"}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (400, "invalid_phone")

    assert await _send(client, h, "01712345678") == 202
    wrong = "000000" if _code(sms) != "000000" else "111111"
    for _ in range(5):
        assert await _verify(client, h, wrong) == (400, "invalid_code")
    assert await _verify(client, h, _code(sms)) == (429, "too_many_attempts")

    assert [await _send(client, h, "01712345678") for _ in range(3)] == [202, 202, 429]

    # Another account can't keep texting the same number either.
    other = await _user(client, "karim")
    assert await _send(client, other, "01712345678") == 429
    assert await _send(client, other, "01812345678") == 202


async def test_new_code_replaces_old(client: AsyncClient, sms: list[tuple[str, str]]) -> None:
    h = await _user(client, "rahim")
    await _send(client, h, "01712345678")
    first = _code(sms)
    await _send(client, h, "01812345678")
    second = _code(sms)
    if first != second:
        assert await _verify(client, h, first) == (400, "invalid_code")
    r = await client.post("/api/auth/me/phone/otp/verify", json={"code": second}, headers=h)
    assert r.json()["phone"] == "+8801812345678"
