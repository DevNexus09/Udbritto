import hashlib
import hmac
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuthToken, RefreshToken, User
from app.services.effects import after_commit
from app.services.email import Lang, send_email
from app.services.sms import send_sms

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_BD_MOBILE = re.compile(r"^(?:\+?88)?(01[3-9]\d{8})$")


class AuthError(Exception):
    def __init__(self, code: str, status: int = 400, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after  # seconds, for 423/429


def normalize_phone(raw: str) -> str:
    """Accept 01XXXXXXXXX / +8801XXXXXXXXX / Bangla digits / spaces and dashes; return E.164."""
    cleaned = re.sub(r"[\s\-()]", "", raw.translate(_BN_DIGITS))
    m = _BD_MOBILE.match(cleaned)
    if not m:
        raise AuthError("invalid_phone")
    return "+88" + m.group(1)


def _now() -> datetime:
    return datetime.now(UTC)


_hasher = PasswordHasher()  # argon2id with the library's current recommended parameters
# Verified against when the login is unknown, so both failure paths cost one argon2 verify.
_DUMMY_HASH = _hasher.hash("udbritto-dummy-password")

PASSWORD_MIN, PASSWORD_MAX = 10, 128
LOCK_AFTER = 5  # failures per lockout step
LOCK_BASE, LOCK_MAX = timedelta(minutes=15), timedelta(hours=24)


@cache
def _common_passwords() -> frozenset[str]:
    path = Path(__file__).parent.parent / "assets" / "common_passwords.txt"
    return frozenset(line.strip().lower() for line in path.read_text().splitlines() if line)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    # InvalidHashError: the "!" placeholder on deleted / migrated rows.
    except (VerificationError, InvalidHashError):
        return False


def check_password_strength(password: str, username: str, email: str) -> None:
    lowered = password.lower()
    if (
        not PASSWORD_MIN <= len(password) <= PASSWORD_MAX
        or lowered in _common_passwords()
        or lowered in (username.lower(), email.lower())
    ):
        raise AuthError("password_weak", 422)


def lock_duration(failed_logins: int) -> timedelta | None:
    """Every LOCK_AFTER-th failure locks: 15 min, then doubling per further lockout, max 24 h."""
    if failed_logins == 0 or failed_logins % LOCK_AFTER:
        return None
    step = failed_logins // LOCK_AFTER - 1
    return min(LOCK_BASE * (1 << min(step, 7)), LOCK_MAX)  # 15 min * 2^7 already exceeds 24 h


async def authenticate(db: AsyncSession, login: str, password: str) -> User:
    """Username or email + password. Unknown user and wrong password fail identically."""
    login = login.strip().lower()
    col = User.email if "@" in login else User.username
    user = await db.scalar(
        select(User).where(col == login, User.deleted_at.is_(None)).with_for_update()
    )
    if user is None:
        verify_password(_DUMMY_HASH, password)
        raise AuthError("invalid_credentials", 401)

    now = _now()
    if user.locked_until and user.locked_until > now:
        retry_after = int((user.locked_until - now).total_seconds()) + 1
        await db.rollback()  # release the row lock
        raise AuthError("account_locked", 423, retry_after)

    if not verify_password(user.password_hash, password):
        user.failed_logins += 1
        if lock := lock_duration(user.failed_logins):
            user.locked_until = now + lock
        await db.commit()
        raise AuthError("invalid_credentials", 401)

    if user.suspended_at is not None:  # only after the password: no probing who is suspended
        await db.rollback()
        raise AuthError("account_suspended", 403)
    user.failed_logins, user.locked_until = 0, None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    await db.commit()
    return user


def _hmac(value: str) -> str:
    """Hash for one-time secrets in auth_tokens (email links now, phone OTP codes in 1.6)."""
    return hmac.new(get_settings().otp_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


EMAIL_VERIFY_TTL = timedelta(hours=24)
PASSWORD_RESET_TTL = timedelta(hours=1)  # the email template says "1 hour"
EMAIL_LINKS_PER_HOUR = 3


async def issue_email_token(db: AsyncSession, user: User, purpose: str, ttl: timedelta) -> str:
    """New single-use link token; any earlier unused one of the same purpose stops working."""
    now = _now()
    await db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user.id, AuthToken.purpose == purpose, AuthToken.used_at.is_(None)
        )
        .values(used_at=now)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        AuthToken(user_id=user.id, purpose=purpose, token_hash=_hmac(token), expires_at=now + ttl)
    )
    await db.commit()
    return token


async def consume_email_token(db: AsyncSession, token: str, purpose: str) -> User:
    """Mark the token used and return its user (locked). The caller commits."""
    row = await db.scalar(
        select(AuthToken)
        .where(AuthToken.token_hash == _hmac(token), AuthToken.purpose == purpose)
        .with_for_update()
    )
    if row is None or row.used_at is not None:
        raise AuthError("token_invalid", 400)
    if row.expires_at <= _now():
        raise AuthError("token_expired", 410)
    user = await db.get(User, row.user_id, with_for_update=True)
    if user is None or user.deleted_at is not None:
        raise AuthError("token_invalid", 400)
    row.used_at = _now()
    return user


async def _send_link(
    db: AsyncSession, user: User, purpose: str, template: str, path: str, ttl: timedelta
) -> None:
    """Email a fresh single-use link. At most EMAIL_LINKS_PER_HOUR per user and purpose."""
    sent = await db.scalar(
        select(func.count()).where(
            AuthToken.user_id == user.id,
            AuthToken.purpose == purpose,
            AuthToken.created_at > _now() - timedelta(hours=1),
        )
    )
    if (sent or 0) >= EMAIL_LINKS_PER_HOUR:
        raise AuthError("too_many_requests", 429, 3600)
    token = await issue_email_token(db, user, purpose, ttl)
    link = f"{get_settings().web_url}/{path}?token={token}"
    lang: Lang = "en" if user.locale == "en" else "bn"
    await after_commit(
        send_email(user.email, template, {"name": user.first_name, "link": link}, lang)
    )


async def send_verify_email(db: AsyncSession, user: User) -> None:
    """Signup's email counts toward the hourly limit."""
    await _send_link(db, user, "email_verify", "verify_email", "verify", EMAIL_VERIFY_TTL)


async def verify_email(db: AsyncSession, token: str) -> None:
    user = await consume_email_token(db, token, "email_verify")
    user.email_verified_at = user.email_verified_at or _now()
    await db.commit()


async def forgot_password(db: AsyncSession, email: str) -> None:
    """Never reveals whether the email has an account: callers always answer 202."""
    user = await db.scalar(
        select(User).where(User.email == email.strip().lower(), User.deleted_at.is_(None))
    )
    if user is None:
        return
    try:
        await _send_link(db, user, "password_reset", "password_reset", "reset", PASSWORD_RESET_TTL)
    except AuthError:
        pass  # over the hourly limit: stay silent, the earlier link still works


async def send_password_reset(db: AsyncSession, user: User) -> None:
    """Admin-triggered reset link (PLAN AD1). Raises 429 past the hourly limit."""
    await _send_link(db, user, "password_reset", "password_reset", "reset", PASSWORD_RESET_TTL)


def _set_password(user: User, password: str) -> None:
    check_password_strength(password, user.username, user.email)
    user.password_hash = hash_password(password)
    user.password_changed_at = _now()  # kills every access token issued before now
    user.failed_logins, user.locked_until = 0, None


async def revoke_user_families(
    db: AsyncSession, user_id: uuid.UUID, keep_family: uuid.UUID | None = None
) -> None:
    q = update(RefreshToken).where(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    )
    if keep_family:
        q = q.where(RefreshToken.family_id != keep_family)
    await db.execute(q.values(revoked_at=_now()))


async def reset_password(db: AsyncSession, token: str, password: str) -> None:
    user = await consume_email_token(db, token, "password_reset")
    _set_password(user, password)
    # Opening the emailed link proves the address too.
    user.email_verified_at = user.email_verified_at or _now()
    await revoke_user_families(db, user.id)
    await db.commit()


async def change_password(
    db: AsyncSession, user: User, current: str, new: str, refresh_token: str | None
) -> None:
    """Every other session is logged out; the caller's own refresh family survives."""
    await authenticate(db, user.username, current)  # counts toward lockout like a login
    keep = None
    if refresh_token:
        keep = await db.scalar(
            select(RefreshToken.family_id).where(
                RefreshToken.token_hash == _hash_token(refresh_token),
                RefreshToken.user_id == user.id,
            )
        )
    await db.refresh(user, with_for_update=True)
    _set_password(user, new)
    await revoke_user_families(db, user.id, keep)
    await db.commit()


def _otp_hash(user_id: uuid.UUID, phone: str, code: str) -> str:
    return _hmac(f"{user_id}:{phone}:{code}")


async def send_phone_otp(db: AsyncSession, user: User, raw_phone: str) -> None:
    """Text a 6-digit code to verify `raw_phone` as the user's own number."""
    s = get_settings()
    phone = normalize_phone(raw_phone)
    owner = await db.scalar(select(User.id).where(User.phone == phone))
    if owner is not None and owner != user.id:
        raise AuthError("phone_taken", 409)

    now = _now()
    window = now - timedelta(minutes=15)
    # Per account and per number, so many accounts can't flood one phone either.
    for cond in (AuthToken.user_id == user.id, AuthToken.phone == phone):
        sent = await db.scalar(
            select(func.count()).where(
                cond, AuthToken.purpose == "phone_otp", AuthToken.created_at > window
            )
        )
        if (sent or 0) >= s.otp_sends_per_phone_per_15min:
            raise AuthError("too_many_requests", 429, 15 * 60)

    code = f"{secrets.randbelow(10**6):06d}"
    # A new code replaces any earlier unused one.
    await db.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user.id,
            AuthToken.purpose == "phone_otp",
            AuthToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    db.add(
        AuthToken(
            user_id=user.id,
            purpose="phone_otp",
            phone=phone,
            token_hash=_otp_hash(user.id, phone, code),
            expires_at=now + timedelta(minutes=s.otp_minutes),
        )
    )
    await db.commit()
    await send_sms(phone, f"Udbritto কোড: {code}. {s.otp_minutes} মিনিটের মধ্যে ব্যবহার করুন।")


async def verify_phone_otp(db: AsyncSession, user: User, code: str) -> None:
    s = get_settings()
    code = code.strip().translate(_BN_DIGITS)
    now = _now()
    otp = await db.scalar(
        select(AuthToken)
        .where(
            AuthToken.user_id == user.id,
            AuthToken.purpose == "phone_otp",
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > now,
        )
        .order_by(AuthToken.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if otp is None or otp.phone is None:
        raise AuthError("invalid_code")
    if otp.attempts >= s.otp_max_attempts:
        raise AuthError("too_many_attempts", 429)
    if not hmac.compare_digest(otp.token_hash, _otp_hash(user.id, otp.phone, code)):
        otp.attempts += 1
        await db.commit()
        raise AuthError("invalid_code")

    otp.used_at = now
    user.phone, user.phone_verified_at = otp.phone, now
    try:
        await db.commit()
    except IntegrityError as e:  # someone else verified the same number meanwhile
        await db.rollback()
        raise AuthError("phone_taken", 409) from e


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


JWT_ISS, JWT_AUD = "udbritto", "udbritto-api"


def create_access_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = _now()
    payload = {
        "sub": str(user_id),
        "iss": JWT_ISS,
        "aud": JWT_AUD,
        "iat": now.timestamp(),  # fractional, so a password change can't share its second
        "exp": now + timedelta(minutes=s.access_token_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> tuple[uuid.UUID, float]:
    """Return (user_id, iat as epoch seconds)."""
    try:
        payload = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=["HS256"],
            issuer=JWT_ISS,
            audience=JWT_AUD,
            options={"require": ["sub", "iss", "aud", "iat", "exp"]},
        )
        return uuid.UUID(payload["sub"]), float(payload["iat"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as e:
        raise AuthError("invalid_token", 401) from e


_USERNAME = re.compile(r"^[a-z0-9_.]{3,30}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


async def signup(
    db: AsyncSession, first_name: str, last_name: str, username: str, email: str, password: str
) -> User:
    username, email = username.strip().lower(), email.strip().lower()
    if not _USERNAME.match(username):
        raise AuthError("username_invalid", 422)
    if len(email) > 254 or not _EMAIL.match(email):
        raise AuthError("email_invalid", 422)
    check_password_strength(password, username, email)
    user = User(
        first_name=first_name.strip(),
        last_name=last_name.strip(),
        username=username,
        email=email,
        password_hash=hash_password(password),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as e:  # the unique indexes decide races between parallel signups
        await db.rollback()
        taken = "username_taken" if "uq_users_username" in str(e.orig) else "email_taken"
        raise AuthError(taken, 409) from e
    return user


async def issue_refresh_token(
    db: AsyncSession, user_id: uuid.UUID, family_id: uuid.UUID | None = None
) -> str:
    token = secrets.token_urlsafe(32)
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=_hash_token(token),
            family_id=family_id or uuid.uuid4(),
            expires_at=_now() + timedelta(days=get_settings().refresh_token_days),
        )
    )
    await db.commit()
    return token


# Two tabs (or a double-mounted effect) can refresh with the same token at once.
REUSE_GRACE = timedelta(seconds=30)


async def _revoke_family(db: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()


async def rotate_refresh_token(db: AsyncSession, token: str) -> tuple[uuid.UUID, str]:
    """Return (user_id, new_refresh_token).

    Reusing a rotated token revokes its whole family, unless it was rotated within
    REUSE_GRACE and the family is still live (i.e. not logged out or already revoked).
    """
    now = _now()
    row = await db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == _hash_token(token)).with_for_update()
    )
    if row is None or row.expires_at <= now:
        raise AuthError("invalid_token", 401)
    if row.revoked_at is not None:
        live = await db.scalar(
            select(func.count()).where(
                RefreshToken.family_id == row.family_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
        )
        if live and now - row.revoked_at < REUSE_GRACE:
            return row.user_id, await issue_refresh_token(db, row.user_id, row.family_id)
        await _revoke_family(db, row.family_id, now)
        raise AuthError("invalid_token", 401)

    row.revoked_at = now
    new_token = await issue_refresh_token(db, row.user_id, row.family_id)
    return row.user_id, new_token


async def revoke_refresh_family(db: AsyncSession, token: str) -> uuid.UUID | None:
    """Logout: end the whole session family, so grace-window reuse can't revive it.
    Returns the token's user, if the token was known."""
    row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash_token(token)))
    if row is None:
        return None
    await _revoke_family(db, row.family_id, _now())
    return row.user_id
