"""Relief zones the viewer is inside (for the banner). Admins manage zones in routers/admin.py."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import current_user
from app.models import Org, User
from app.schemas.relief import ReliefZoneOut
from app.services.relief import zones_at

router = APIRouter(prefix="/relief-zones", tags=["relief"])


@router.get("/active")
async def active_for_me(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[ReliefZoneOut]:
    org = await db.get(Org, user.org_id) if user.org_id else None
    if org is None:
        return []
    zones = await zones_at(db, org.lat, org.lng, datetime.now(UTC))
    return [ReliefZoneOut.model_validate(z) for z in zones]
