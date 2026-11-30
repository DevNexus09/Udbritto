from datetime import datetime
from typing import get_args
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

from app.services.notify import NotificationType

# The API POSTs to the endpoint, so only real browser push services are allowed (no SSRF).
PUSH_HOSTS = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)


class NotificationOut(BaseModel):
    id: int
    type: NotificationType
    title: str
    body: str
    url: str
    read_at: datetime | None
    created_at: datetime


class Keys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class SubscriptionIn(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: Keys

    @field_validator("endpoint")
    @classmethod
    def _push_service(cls, v: str) -> str:
        u = urlparse(v)
        host = u.hostname or ""
        if u.scheme != "https" or not any(host == h or host.endswith("." + h) for h in PUSH_HOSTS):
            raise ValueError("unknown push service")
        return v


class PrefsIO(BaseModel):
    muted: list[NotificationType] = Field(max_length=len(get_args(NotificationType)))
    email_fallback: bool = True  # email critical events when this user has no push


class CountOut(BaseModel):
    count: int


class PushConfigOut(BaseModel):
    vapid_public_key: str
