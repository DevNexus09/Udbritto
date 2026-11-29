import sentry_sdk
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.ratelimit import RateLimit
from app.routers import (
    admin,
    ai,
    assistant,
    auth,
    fees,
    jobs,
    listings,
    needs,
    notifications,
    orders,
    orgs,
)

settings = get_settings()

if settings.sentry_dsn:
    # send_default_pii off: no phone numbers or IPs leave for Sentry.
    sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env, traces_sample_rate=0.05)

app = FastAPI(title="Udbritto API", version="0.1.0")

# Inside CORS, so a 429 still carries CORS headers and the web app can read it.
app.add_middleware(
    RateLimit, per_minute=settings.rate_limit_per_minute, enabled=settings.env != "test"
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
# All routes live under /api so the web dev server can proxy one prefix.
app.include_router(auth.router, prefix="/api")
app.include_router(orgs.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(listings.router, prefix="/api")
app.include_router(ai.router, prefix="/api")
app.include_router(needs.router, prefix="/api")
app.include_router(orders.router, prefix="/api")
app.include_router(assistant.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")
app.include_router(jobs.router, prefix="/api")
app.include_router(fees.router, prefix="/api")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
