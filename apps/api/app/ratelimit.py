"""Per-IP request ceiling on every route (PLAN Phase 9), on top of the per-phone/org/user limits
inside the routers.

shortcut: in-memory fixed one-minute window, so each Cloud Run instance counts on its own and a
burst can straddle two windows. Move to Redis (or Cloud Armor) if the API runs on several
instances or gets abused. (slowapi can't see routes inside FastAPI 0.165's included routers.)
"""

import json
import time

from starlette.types import ASGIApp, Receive, Scope, Send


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
            ip = scope["client"][0] if scope.get("client") else "-"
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
