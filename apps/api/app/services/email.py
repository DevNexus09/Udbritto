"""Transactional email (password reset, email verification, invoices). `console` logs the
rendered message (dev/test); `resend` sends it over Resend's HTTPS API; `smtp` over SMTP."""

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Any, Literal

import httpx

from app.config import get_settings

log = logging.getLogger("udbritto.email")

Lang = Literal["bn", "en"]

# template -> lang -> (subject, body). Params are str.format fields, listed per template.
TEMPLATES: dict[str, dict[Lang, tuple[str, str]]] = {
    # params: name, link
    "verify_email": {
        "bn": (
            "উদ্বৃত্ত: ইমেইল যাচাই করুন",
            "{name}, আপনার ইমেইল যাচাই করতে এই লিংকে যান:\n{link}\n\n"
            "আপনি অ্যাকাউন্ট না খুলে থাকলে এই ইমেইল উপেক্ষা করুন।",
        ),
        "en": (
            "Udbritto: verify your email",
            "{name}, open this link to verify your email:\n{link}\n\n"
            "If you didn't sign up, ignore this email.",
        ),
    },
    # params: name, link
    "password_reset": {
        "bn": (
            "উদ্বৃত্ত: পাসওয়ার্ড রিসেট",
            "{name}, নতুন পাসওয়ার্ড দিতে এই লিংকে যান (১ ঘণ্টা কার্যকর):\n{link}\n\n"
            "আপনি অনুরোধ না করে থাকলে এই ইমেইল উপেক্ষা করুন।",
        ),
        "en": (
            "Udbritto: reset your password",
            "{name}, open this link to set a new password (valid 1 hour):\n{link}\n\n"
            "If you didn't ask for this, ignore this email.",
        ),
    },
    # params: title, body, link — a bell notification for a user without push (services/notify)
    "notification": {
        "bn": ("উদ্বৃত্ত: {title}", "{body}\n\n{link}"),
        "en": ("Udbritto: {title}", "{body}\n\n{link}"),
    },
}


def render(template: str, params: dict[str, Any], lang: Lang) -> tuple[str, str]:
    subject, body = TEMPLATES[template][lang]
    return subject.format(**params), body.format(**params)


async def send_email(to: str, template: str, params: dict[str, Any], lang: Lang = "bn") -> None:
    s = get_settings()
    subject, body = render(template, params, lang)
    if s.email_backend == "console":
        log.warning("Email to %s: %s\n%s", to, subject, body)
        return
    if s.email_backend == "smtp":
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from or s.email_from, to, subject
        msg.set_content(body)
        await asyncio.to_thread(_send_smtp, msg)
        return
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {s.resend_api_key}"},
            json={"from": s.email_from, "to": [to], "subject": subject, "text": body},
        )
        r.raise_for_status()


def _send_smtp(msg: EmailMessage) -> None:
    s = get_settings()
    smtp_cls = smtplib.SMTP_SSL if s.smtp_security == "ssl" else smtplib.SMTP
    with smtp_cls(s.smtp_host, s.smtp_port, timeout=10) as c:
        if s.smtp_security == "starttls":
            c.starttls()
        if s.smtp_user:
            c.login(s.smtp_user, s.smtp_password)
        c.send_message(msg)
