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

    # shortcut: admins are an env list of E.164 phones, not a table. Move to a table if the
    # admin team grows past a handful or needs self-service.
    admin_phones: list[str] = []

    # Cloudflare R2 (S3 API). Docs bucket: private, CORS allowing PUT from the web app.
    r2_account_id: str = "dev"
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_docs_bucket: str = "udbritto-docs"
    # Photos bucket: public read (R2 public URL or custom domain), CORS allowing PUT.
    r2_photos_bucket: str = "udbritto-photos"
    photos_public_url: str = "https://photos.example.invalid"

    # Empty: the SDK finds its own credentials (ANTHROPIC_API_KEY env or `ant auth login`).
    anthropic_api_key: str = ""
    # Switch to claude-haiku-5-5 only if it scores the same on tests/eval (PLAN §4).
    ai_model: str = "claude-opus-5-5"
    ai_parses_per_org_per_day: int = 30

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
    if s.env == "prod" and not (s.r2_access_key_id and s.r2_secret_access_key):
        raise RuntimeError("Set R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY in production")
    return s
