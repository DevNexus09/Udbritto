from typing import Any

import pytest

from app.config import Settings, check_prod
from app.services.email import render, send_email

GOOD: dict[str, Any] = {
    "env": "prod",
    "jwt_secret": "j" * 40,
    "otp_secret": "o" * 40,
    "jobs_secret": "s" * 40,
    "cookie_secure": True,
    "r2_access_key_id": "k",
    "r2_secret_access_key": "k",
    "vapid_private_key": "k",
    "vapid_public_key": "k",
    "cors_origins": ["https://app.udbritto.com"],
    "web_url": "https://app.udbritto.com",
    "email_backend": "resend",
    "resend_api_key": "re_x",
    "sentry_dsn": "https://x@sentry.io/1",
    "photos_public_url": "https://photos.udbritto.com",
    "anthropic_api_key": "sk",
    "gemini_api_key": "g",
}


def test_good_prod_config_loads() -> None:
    check_prod(Settings(**GOOD))


@pytest.mark.parametrize(
    "bad",
    [
        {"jwt_secret": "dev-only-change-me-dev-only-change-me"},
        {"otp_secret": "change-me-to-64-different-random-chars"},
        {"jobs_secret": ""},
        {"cookie_secure": False},
        {"r2_secret_access_key": ""},
        {"vapid_public_key": ""},
        {"cors_origins": ["*"]},
        {"email_backend": "console"},
        {"web_url": "http://localhost:5173"},
        {"web_url": "http://app.udbritto.com"},
        {"resend_api_key": ""},
        {"sentry_dsn": ""},
        {"photos_public_url": "https://photos.example.invalid"},
        {"anthropic_api_key": ""},
        {"gemini_api_key": "", "openrouter_api_key": ""},
    ],
)
def test_unsafe_prod_value_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match="Production config"):
        check_prod(Settings(**{**GOOD, **bad}))


async def test_console_email_logs_rendered_message(caplog: pytest.LogCaptureFixture) -> None:
    await send_email("a@example.com", "verify_email", {"name": "Rina", "link": "https://x/v"}, "en")
    assert "Udbritto: verify your email" in caplog.text and "https://x/v" in caplog.text
    subject, body = render("password_reset", {"name": "রিনা", "link": "L"}, "bn")
    assert "পাসওয়ার্ড" in subject and "রিনা" in body and "L" in body
