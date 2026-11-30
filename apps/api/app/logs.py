"""Structured logs (PLAN PL5): one JSON line per log record in prod, plain text elsewhere, each
carrying the request id. Request lines hold method, route template, status and ms — never
query strings, bodies, phones or emails."""

import json
import logging
import logging.config
import time
import uuid
from contextvars import ContextVar
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id: ContextVar[str] = ContextVar("request_id", default="-")
log = logging.getLogger("udbritto.request")


class _RequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "severity": record.levelname,  # Cloud Logging reads this key
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        out.update(getattr(record, "fields", {}))
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False)


def setup(json_logs: bool) -> None:
    plain = "%(levelname)s %(name)s [%(request_id)s] %(message)s"
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"rid": {"()": _RequestId}},
            "formatters": {
                "main": {"()": JsonFormatter} if json_logs else {"format": plain},
            },
            "handlers": {
                "out": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": "main",
                    "filters": ["rid"],
                }
            },
            "root": {"level": "INFO", "handlers": ["out"]},
            # httpx logs full URLs at INFO, and some carry API keys or phones in the query.
            "loggers": {"httpx": {"level": "WARNING"}},
        }
    )


def _trace_id(scope: Scope) -> str:
    name: bytes
    value: bytes
    for name, value in scope.get("headers", []):
        if name == b"x-cloud-trace-context":  # "TRACE_ID/SPAN_ID;o=1"
            if rid := value.decode("latin-1").split("/", 1)[0].strip():
                return rid[:64]
    return uuid.uuid4().hex


class RequestLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = request_id.set(_trace_id(scope))
        start, status = time.perf_counter(), 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            # FastAPI 0.165 keeps included routers' paths unprefixed; all of them sit under /api.
            path = getattr(scope.get("route"), "path", None)
            if path and not path.startswith("/api"):
                path = "/api" + path
            fields = {
                "method": scope["method"],
                # The template (/api/orders/{order_id}), not the raw path with ids.
                "path": path or "unmatched",
                "status": status,
                "ms": round((time.perf_counter() - start) * 1000, 1),
            }
            log.info("%(method)s %(path)s %(status)s %(ms)sms", fields, extra={"fields": fields})
            request_id.reset(token)
