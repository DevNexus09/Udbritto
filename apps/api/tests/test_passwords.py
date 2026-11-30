from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import auth

GOOD = "correct horse battery"


async def _user(db: AsyncSession, password: str = GOOD) -> User:
    u = User(
        first_name="Rahim",
        last_name="Uddin",
        username="rahim",
        email="rahim@example.com",
        password_hash=auth.hash_password(password),
    )
    db.add(u)
    await db.commit()
    return u


def test_hash_and_verify() -> None:
    h = auth.hash_password(GOOD)
    assert h.startswith("$argon2id$")
    assert auth.verify_password(h, GOOD)
    assert not auth.verify_password(h, GOOD + "x")
    assert not auth.verify_password("!", GOOD)  # placeholder hash never matches


@pytest.mark.parametrize(
    "pw",
    ["short1234", "x" * 129, "1234567890", "QwertyUiop", "rahim_uddin1", "Rahim@Example.com"],
)
def test_weak_passwords(pw: str) -> None:
    with pytest.raises(auth.AuthError) as e:
        auth.check_password_strength(pw, "rahim_uddin1", "rahim@example.com")
    assert (e.value.code, e.value.status) == ("password_weak", 422)


def test_strong_password() -> None:
    auth.check_password_strength(GOOD, "rahim", "rahim@example.com")
    auth.check_password_strength("x" * 128, "rahim", "rahim@example.com")


def test_lock_duration_doubles_and_caps() -> None:
    assert [auth.lock_duration(n) for n in (0, 1, 4, 6)] == [None] * 4
    mins = [auth.lock_duration(5 * k) for k in range(1, 10)]
    assert mins == [timedelta(minutes=15 * 2**i) for i in range(7)] + [timedelta(hours=24)] * 2


async def test_login_by_username_and_email(db: AsyncSession) -> None:
    u = await _user(db)
    assert (await auth.authenticate(db, " Rahim ", GOOD)).id == u.id
    assert (await auth.authenticate(db, "RAHIM@example.com", GOOD)).id == u.id


async def test_unknown_user_runs_dummy_verify(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _user(db)
    calls: list[str] = []
    real = auth.verify_password

    def spy(h: str, p: str) -> bool:
        calls.append(h)
        return real(h, p)

    monkeypatch.setattr(auth, "verify_password", spy)

    errors = []
    for login in ("nobody", "rahim"):
        with pytest.raises(auth.AuthError) as e:
            await auth.authenticate(db, login, "wrong password!")
        errors.append((e.value.code, e.value.status))

    assert errors == [("invalid_credentials", 401)] * 2  # identical for unknown and wrong
    assert calls[0] == auth._DUMMY_HASH and len(calls) == 2


async def test_lockout_then_doubling_then_reset(db: AsyncSession) -> None:
    u = await _user(db)

    async def fail() -> auth.AuthError:
        with pytest.raises(auth.AuthError) as e:
            await auth.authenticate(db, "rahim", "wrong password!")
        return e.value

    for _ in range(4):
        assert (await fail()).code == "invalid_credentials"
    assert (await fail()).code == "invalid_credentials"  # 5th failure locks
    await db.refresh(u)
    assert u.locked_until is not None
    assert timedelta(minutes=14) < u.locked_until - datetime.now(UTC) <= timedelta(minutes=15)

    locked = await fail()  # even the right password is refused while locked
    with pytest.raises(auth.AuthError) as e:
        await auth.authenticate(db, "rahim", GOOD)
    assert locked.code == e.value.code == "account_locked" and e.value.status == 423
    assert e.value.retry_after and 14 * 60 < e.value.retry_after <= 15 * 60 + 1

    # Window passes; five more failures lock for twice as long.
    u.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    for _ in range(5):
        await fail()
    await db.refresh(u)
    assert u.failed_logins == 10
    assert u.locked_until is not None
    assert timedelta(minutes=29) < u.locked_until - datetime.now(UTC) <= timedelta(minutes=30)

    # Success after the window resets the counter.
    u.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    await auth.authenticate(db, "rahim", GOOD)
    await db.refresh(u)
    assert u.failed_logins == 0
    assert u.locked_until is None


async def test_deleted_user_cannot_log_in(db: AsyncSession) -> None:
    u = await _user(db)
    u.deleted_at = datetime.now(UTC)
    await db.commit()
    with pytest.raises(auth.AuthError) as e:
        await auth.authenticate(db, "rahim", GOOD)
    assert e.value.code == "invalid_credentials"
