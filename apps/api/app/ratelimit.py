"""Per-IP request ceiling on every route (PLAN Phase 9), on top of the per-phone/org/user limits
inside the routers.

shortcut: in-memory fixed one-minute window, so each Cloud Run instance counts on its own and a
burst can straddle two windows. Move to Redis (or Cloud Armor) if the API runs on several
instances or gets abused. (slowapi can't see routes inside FastAPI 0.165's included routers.)
"""

import json
import time

from starlette.types import ASGIApp, Receive, Scope, Send


def client_ip(scope: Scope) -> str:
    """The caller's IP. Cloud Run's front end appends the real client to X-Forwarded-For, so the
    rightmost entry is trusted and anything left of it is whatever the caller sent.

    shortcut: no trusted-proxy list, so this assumes nothing sits between Cloud Run's front end
    and the app; skip known proxy IPs from the right if a load balancer/CDN is added in front.
    """
    name: bytes
    value: bytes
    for name, value in scope.get("headers", []):
        if name == b"x-forwarded-for":
            if ip := value.decode("latin-1").rsplit(",", 1)[-1].strip():
                return ip
    return str(scope["client"][0]) if scope.get("client") else "-"


class Throttle:
    """At most `limit` hits per key in each fixed `seconds` window (same in-memory shortcut as
    RateLimit above: per instance, bursts can straddle two windows)."""

    def __init__(self, limit: int, seconds: int) -> None:
        self.limit, self.seconds = limit, seconds
        self.window = 0
        self.counts: dict[str, int] = {}

    def hit(self, key: str) -> int | None:
        """Count a hit; return seconds until the window resets if over the limit, else None."""
        now = time.monotonic()
        if (window := int(now // self.seconds)) != self.window:
            self.window, self.counts = window, {}
        self.counts[key] = n = self.counts.get(key, 0) + 1
        return self.seconds - int(now % self.seconds) if n > self.limit else None


class RateLimit:
    def __init__(self, app: ASGIApp, per_minute: int, enabled: bool = True) -> None:
        self.app, self.per_minute, self.enabled = app, per_minute, enabled
        self.window = 0
        self.counts: dict[str, int] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and self.enabled and scope["method"] != "OPTIONS":
            window = int(time.monotonic() // 60)
            if window != self.window:  # a new minute: forget every IP, so memory stays bounded
                self.window, self.counts = window, {}
            ip = client_ip(scope)
            self.counts[ip] = n = self.counts.get(ip, 0) + 1
            if n > self.per_minute:
                await send(
                    {
                        "type": "http.response.start",
                        "status": 429,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"retry-after", str(60 - int(time.monotonic() % 60)).encode()),
                        ],
                    }
                )
                body = json.dumps({"detail": "too_many_requests"}).encode()
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
