from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://localhost/udbritto"

    # Signs access tokens. Must be long and random in prod.
    jwt_secret: str = Field(default="dev-only-change-me-dev-only-change-me", min_length=32)
    # HMAC key for hashing OTP codes, kept separate so rotating one doesn't break the other.
    otp_secret: str = Field(default="dev-only-otp-secret-dev-only-otp-secret", min_length=32)

    access_token_minutes: int = 15
    refresh_token_days: int = 30
    otp_minutes: int = 5
    otp_max_attempts: int = 5
    otp_sends_per_phone_per_15min: int = 3
    otp_sends_per_ip_per_hour: int = 20

    sms_backend: Literal["console"] = "console"

    cors_origins: list[str] = ["http://localhost:5173"]
    # API and web app must share a site (e.g. api.udbritto.com + app.udbritto.com) for Lax.
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict"] = "lax"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.env == "prod" and ("dev-only" in s.jwt_secret or "dev-only" in s.otp_secret):
        raise RuntimeError("Set JWT_SECRET and OTP_SECRET in production")
    if s.env == "prod" and not s.cookie_secure:
        raise RuntimeError("COOKIE_SECURE must be true in production")
    return s
