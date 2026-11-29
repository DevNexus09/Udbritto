import hashlib
import hmac
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import OtpCode, RefreshToken, User
from app.services.sms import send_sms

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_BD_MOBILE = re.compile(r"^(?:\+?88)?(01[3-9]\d{8})$")


class AuthError(Exception):
    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def normalize_phone(raw: str) -> str:
    """Accept 01XXXXXXXXX / +8801XXXXXXXXX / Bangla digits / spaces and dashes; return E.164."""
    cleaned = re.sub(r"[\s\-()]", "", raw.translate(_BN_DIGITS))
    m = _BD_MOBILE.match(cleaned)
    if not m:
        raise AuthError("invalid_phone")
    return "+88" + m.group(1)


def _now() -> datetime:
    return datetime.now(UTC)


def _hash_otp(phone: str, code: str) -> str:
    key = get_settings().otp_secret.encode()
    return hmac.new(key, f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def send_otp(db: AsyncSession, raw_phone: str, ip: str | None) -> None:
    s = get_settings()
    phone = normalize_phone(raw_phone)
    now = _now()

    phone_count = await db.scalar(
        select(func.count()).where(
            OtpCode.phone == phone, OtpCode.created_at > now - timedelta(minutes=15)
        )
    )
    if (phone_count or 0) >= s.otp_sends_per_phone_per_15min:
        raise AuthError("too_many_requests", 429)
    if ip:
        ip_count = await db.scalar(
            select(func.count()).where(
                OtpCode.ip == ip, OtpCode.created_at > now - timedelta(hours=1)
            )
        )
        if (ip_count or 0) >= s.otp_sends_per_ip_per_hour:
            raise AuthError("too_many_requests", 429)

    code = f"{secrets.randbelow(10**6):06d}"
    # A new code replaces any earlier unused one.
    await db.execute(
        update(OtpCode)
        .where(OtpCode.phone == phone, OtpCode.consumed_at.is_(None))
        .values(consumed_at=now)
    )
    db.add(
        OtpCode(
            phone=phone,
            code_hash=_hash_otp(phone, code),
            ip=ip,
            expires_at=now + timedelta(minutes=s.otp_minutes),
        )
    )
    await db.commit()
    await send_sms(phone, f"Udbritto কোড: {code}. {s.otp_minutes} মিনিটের মধ্যে ব্যবহার করুন।")


async def verify_otp(db: AsyncSession, raw_phone: str, code: str) -> User:
    s = get_settings()
    phone = normalize_phone(raw_phone)
    code = code.strip().translate(_BN_DIGITS)
    now = _now()

    otp = await db.scalar(
        select(OtpCode)
        .where(OtpCode.phone == phone, OtpCode.consumed_at.is_(None), OtpCode.expires_at > now)
        .order_by(OtpCode.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if otp is None or otp.attempts >= s.otp_max_attempts:
        raise AuthError("invalid_code")

    if not hmac.compare_digest(otp.code_hash, _hash_otp(phone, code)):
        otp.attempts += 1
        await db.commit()
        raise AuthError("invalid_code")

    otp.consumed_at = now
    user = await db.scalar(select(User).where(User.phone == phone))
    if user is None:
        user = User(phone=phone)
        db.add(user)
    await db.commit()
    return user


def create_access_token(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = _now()
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> uuid.UUID:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as e:
        raise AuthError("invalid_token", 401) from e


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


async def revoke_refresh_family(db: AsyncSession, token: str) -> None:
    """Logout: end the whole session family, so grace-window reuse can't revive it."""
    row = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash_token(token)))
    if row is not None:
        await _revoke_family(db, row.family_id, _now())
