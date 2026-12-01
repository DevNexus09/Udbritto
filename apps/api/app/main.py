import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import logs
from app.config import get_settings
from app.db import get_session
from app.ratelimit import RateLimit
from app.routers import (
    admin,
    ai,
    assistant,
    auth,
    events,
    fees,
    jobs,
    listings,
    needs,
    notifications,
    orders,
    orgs,
    relief,
    templates,
)
from app.services import assistant as assistant_service
from app.services import storage

settings = get_settings()
logs.setup(json_logs=settings.env == "prod")

if settings.sentry_dsn:
    # send_default_pii off: no phone numbers or IPs leave for Sentry.
    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env, traces_sample_rate=0.05)


class SecurityHeaders:
    HEADERS = [
        (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"x-frame-options", b"DENY"),
    ]

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *self.HEADERS]
            await send(message)

        await self.app(scope, receive, send_wrapper if scope["type"] == "http" else send)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await assistant_service.close_http()  # the shared LLM client, opened on first use


prod = settings.env == "prod"
app = FastAPI(
    lifespan=lifespan,
    title="Udbritto API",
    version="0.1.0",
    docs_url=None if prod else "/docs",
    redoc_url=None if prod else "/redoc",
    openapi_url=None if prod else "/openapi.json",
)

# Added innermost first. SSE (text/event-stream) is excluded from gzip by Starlette.
app.add_middleware(GZipMiddleware, minimum_size=1000)
# Inside CORS, so a 429 still carries CORS headers and the web app can read it.
app.add_middleware(
    RateLimit, per_minute=settings.rate_limit_per_minute, enabled=settings.env != "test"
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)
app.add_middleware(SecurityHeaders)
app.add_middleware(logs.RequestLog)  # outermost: logs every response, 429s included
# All routes live under /api so the web dev server can proxy one prefix.
app.include_router(auth.router, prefix="/api")
app.include_router(orgs.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(events.router, prefix="/api")
app.include_router(relief.router, prefix="/api")
app.include_router(templates.router, prefix="/api")  # before listings: /listings/{id}
app.include_router(listings.router, prefix="/api")
app.include_router(ai.router, prefix="/api")
app.include_router(needs.router, prefix="/api")
app.include_router(orders.router, prefix="/api")
app.include_router(assistant.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")
app.include_router(jobs.router, prefix="/api")
app.include_router(jobs.health_router, prefix="/api")
app.include_router(fees.router, prefix="/api")
if storage.local_mode():  # dev without R2 keys: uploads go to apps/api/.dev-storage
    from app.routers import dev_storage

    app.include_router(dev_storage.router, prefix="/api")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/health/ready", response_model=None)
async def ready(db: AsyncSession = Depends(get_session)) -> dict[str, str] | JSONResponse:
    try:
        async with asyncio.timeout(2):
            await db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "db_unavailable"}, status_code=503)
    return {"status": "ok"}
