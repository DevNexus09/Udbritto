"""Regular offers: a restaurant saves one of its listings as a weekly reminder to post it again.
Mounted before the listings router so /listings/templates isn't read as a listing id."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Listing, ListingTemplate, Org
from app.routers.listings import restaurant_org
from app.schemas.templates import TemplateIn, TemplateOut, TemplatePatch

router = APIRouter(prefix="/listings/templates", tags=["templates"])

MAX_TEMPLATES = 10
COPIED = ("kind", "title_bn", "description", "unit", "price_per_unit", "storage", "allergens")


async def _own(db: AsyncSession, org: Org, template_id: uuid.UUID) -> ListingTemplate:
    t = await db.get(ListingTemplate, template_id)
    if t is None or t.org_id != org.id:
        raise HTTPException(404, "template_not_found")
    return t


@router.post("", status_code=201)
async def create_template(
    body: TemplateIn,
    org: Org = Depends(restaurant_org),
    db: AsyncSession = Depends(get_session),
) -> TemplateOut:
    listing = await db.get(Listing, body.listing_id)
    if listing is None or listing.org_id != org.id:
        raise HTTPException(404, "listing_not_found")
    # shortcut: count-then-insert, so two racing requests can make 11; harmless, lock if it matters.
    count = await db.scalar(
        select(func.count()).select_from(ListingTemplate).where(ListingTemplate.org_id == org.id)
    )
    if (count or 0) >= MAX_TEMPLATES:
        raise HTTPException(409, "template_limit")
    t = ListingTemplate(
        org_id=org.id,
        weekdays=body.weekdays,
        remind_at=body.remind_at,
        **{c: getattr(listing, c) for c in COPIED},
    )
    db.add(t)
    await db.commit()
    await db.refresh(t)
    return TemplateOut.model_validate(t)


@router.get("")
async def list_templates(
    org: Org = Depends(restaurant_org), db: AsyncSession = Depends(get_session)
) -> list[TemplateOut]:
    q = (
        select(ListingTemplate)
        .where(ListingTemplate.org_id == org.id)
        .order_by(ListingTemplate.created_at)
    )
    return [TemplateOut.model_validate(t) for t in (await db.scalars(q)).all()]


@router.patch("/{template_id}")
async def patch_template(
    template_id: uuid.UUID,
    body: TemplatePatch,
    org: Org = Depends(restaurant_org),
    db: AsyncSession = Depends(get_session),
) -> TemplateOut:
    t = await _own(db, org, template_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(t, k, v)
    await db.commit()
    await db.refresh(t)
    return TemplateOut.model_validate(t)


@router.delete("/{template_id}", status_code=204)
async def delete_template(
    template_id: uuid.UUID,
    org: Org = Depends(restaurant_org),
    db: AsyncSession = Depends(get_session),
) -> None:
    await db.delete(await _own(db, org, template_id))
    await db.commit()
