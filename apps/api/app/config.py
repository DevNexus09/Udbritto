from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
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

    sms_backend: Literal["console"] = "console"
    # Transactional email (services/email.py). console = log only (dev/test).
    email_backend: Literal["console", "resend", "smtp"] = "console"
    email_from: str = "Udbritto <no-reply@udbritto.invalid>"
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""  # overrides email_from for smtp (Gmail rewrites other senders anyway)

    # Cloudflare R2 (S3 API). Docs bucket: private, CORS allowing PUT from the web app.
    r2_account_id: str = "dev"
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_docs_bucket: str = "udbritto-docs"
    # Photos bucket: public read (R2 public URL or custom domain), CORS allowing PUT.
    r2_photos_bucket: str = "udbritto-photos"
    photos_public_url: str = "https://photos.example.invalid"

    ai_parses_per_org_per_day: int = 30
    # LLM "provider:model" routes tried in order, falling back on error or an invalid reply.
    # Providers: gemini, openrouter (OpenAI-compatible endpoints, app/services/llm.py).
    # Listing parser: run tests/eval before changing its routes (PLAN §4).
    # Slow thinking model last: nemotron takes ~15 s, the Gemini lites ~2 s when up.
    listing_parse_routes: str = (
        "gemini:gemini-3.5-flash-lite,"
        "gemini:gemini-3.1-flash-lite,"
        "openrouter:nvidia/nemotron-3.5-super-vl:free"
    )
    # In-app assistant (chatbot).
    copilot_llm_answer_routes: str = (
        "gemini:gemini-3.5-flash-lite,"
        "openrouter:nvidia/nemotron-3.5-super-vl:free,"
        "gemini:gemini-3.1-flash-lite"
    )
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    assistant_messages_per_user_per_day: int = 40

    # Road km (straight line x 1.4). Matching/alerts vs browse and "needs near me".
    match_radius_km: float = Field(default=5, gt=0, le=50)
    browse_radius_km: float = Field(default=15, gt=0, le=100)
    kg_per_person: float = Field(default=0.4, gt=0, le=5)  # cooked kg → "feeds N"
    # Where viewers without an approved org may browse: [min_lat, min_lng, max_lat, max_lng].
    # Env as JSON, e.g. PILOT_BBOX=[23.70,90.35,23.90,90.45]. Default: greater Dhaka.
    pilot_bbox: tuple[float, float, float, float] = (23.65, 90.30, 23.95, 90.55)

    @field_validator("listing_parse_routes", "copilot_llm_answer_routes")
    @classmethod
    def _known_providers(cls, v: str) -> str:
        for route in filter(None, (r.strip() for r in v.split(","))):
            provider, _, model = route.partition(":")
            if provider not in ("gemini", "openrouter") or not model:
                raise ValueError(f"bad LLM route {route!r}: want gemini:… or openrouter:…")
        return v

    # Web push (VAPID). Empty private key: push is skipped, the in-app bell still works.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@udbritto.invalid"
    # Cloud Scheduler sends this in X-Job-Secret to /api/internal/jobs/*. Empty: jobs disabled.
    jobs_secret: str = ""

    # Platform fee: % of food value on completed sales only (never donations or transport).
    # 0 during the pilot; the ledger is written either way, so turning it on is this one value.
    fee_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)

    # Impact estimates (PLAN §1.5). Rough config values, shown as estimates in the UI.
    impact_taka_per_portion: int = 100  # what a recipient would pay for a meal elsewhere
    impact_taka_per_kg: int = 80  # same, for 1 kg of ingredients
    impact_kg_per_portion: float = 0.4
    impact_co2e_per_kg: float = 2.5  # kg CO2e avoided per kg of food not wasted

    sentry_dsn: str = ""
    rate_limit_per_minute: int = 300  # per client IP, all routes  # empty: error reporting off

    cors_origins: list[str] = ["http://localhost:5173"]
    web_url: str = "http://localhost:5173"  # links in emails (verify, reset) point here
    # API and web app must share a site (e.g. api.udbritto.com + app.udbritto.com) for Lax.
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict"] = "lax"


def _weak(secret: str) -> bool:
    return len(secret) < 32 or "change-me" in secret or "dev-only" in secret


def check_prod(s: Settings) -> None:
    """Refuse to start in prod with a value that is only safe in dev."""
    keys = {"gemini": s.gemini_api_key, "openrouter": s.openrouter_api_key}

    def keyless(raw: str) -> bool:
        return not any(keys[r.split(":")[0].strip()] for r in raw.split(",") if r.strip())

    problems = [
        (_weak(s.jwt_secret) or _weak(s.otp_secret), "JWT_SECRET and OTP_SECRET: 32+ random chars"),
        (_weak(s.jobs_secret), "JOBS_SECRET: 32+ random chars"),
        (not s.cookie_secure, "COOKIE_SECURE must be true"),
        (not (s.r2_access_key_id and s.r2_secret_access_key), "Set R2_ACCESS_KEY_ID/SECRET"),
        (not (s.vapid_private_key and s.vapid_public_key), "Set VAPID_PUBLIC/PRIVATE_KEY"),
        (
            any("localhost" in o or o == "*" for o in s.cors_origins),
            "CORS_ORIGINS must list only the production web origin",
        ),
        (s.email_backend == "console", "EMAIL_BACKEND must not be console"),
        (
            "localhost" in s.web_url or not s.web_url.startswith("https://"),
            "WEB_URL: https prod URL",
        ),
        (s.email_backend == "resend" and not s.resend_api_key, "Set RESEND_API_KEY"),
        (s.email_backend == "smtp" and not s.smtp_host, "Set SMTP_HOST"),
        (not s.sentry_dsn, "Set SENTRY_DSN"),
        (
            any(x in s.photos_public_url for x in (".invalid", "example", "localhost")),
            "Set PHOTOS_PUBLIC_URL",
        ),
        (keyless(s.listing_parse_routes), "Set a key for at least one listing parse route"),
        (keyless(s.copilot_llm_answer_routes), "Set a key for at least one assistant route"),
    ]
    for bad, msg in problems:
        if bad:
            raise RuntimeError(f"Production config: {msg}")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.env == "prod":
        check_prod(s)
    return s
