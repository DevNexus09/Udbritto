from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import admin, ai, auth, listings, needs, orders, orgs

settings = get_settings()

app = FastAPI(title="Udbritto API", version="0.1.0")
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


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
