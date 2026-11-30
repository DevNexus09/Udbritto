"""Monthly fee invoices and impact numbers (PLAN Phase 8)."""

import csv
import io
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import StringConstraints
from sqlalchemy import ColumnElement, case, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import FeeEntry, Listing, Order, Org, User
from app.schemas.fees import ImpactOut, InvoiceOut
from app.services.fees import csv_safe
from app.services.safety_rules import DHAKA

router = APIRouter(tags=["fees"])

Month = Annotated[str, StringConstraints(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]


async def invoice_totals(db: AsyncSession, *where: ColumnElement[bool]) -> list[InvoiceOut]:
    q = (
        select(
            FeeEntry.org_id,
            Org.name_bn,
            FeeEntry.invoice_month,
            func.count(),
            func.sum(FeeEntry.food_value),
            func.sum(FeeEntry.fee_amount),
            func.count(FeeEntry.paid_at),
            func.max(FeeEntry.paid_at),
        )
        .join(Org, Org.id == FeeEntry.org_id)
        .where(*where)
        .group_by(FeeEntry.org_id, Org.name_bn, FeeEntry.invoice_month)
        .order_by(FeeEntry.invoice_month.desc(), Org.name_bn)
    )
    return [
        InvoiceOut(
            org_id=org_id,
            org_name_bn=name,
            month=month,
            orders=n,
            food_value=value,
            fee_amount=fee,
            paid=paid_n == n,
            paid_at=paid_at if paid_n == n else None,
        )
        for org_id, name, month, n, value, fee, paid_n, paid_at in (await db.execute(q)).all()
    ]


async def invoice_csv(db: AsyncSession, org_id: uuid.UUID, month: str) -> Response:
    q = (
        select(FeeEntry, Order, Listing, Org.name_bn)
        .join(Order, Order.id == FeeEntry.order_id)
        .join(Listing, Listing.id == Order.listing_id)
        .join(Org, Org.id == Order.recipient_org_id)
        .where(FeeEntry.org_id == org_id, FeeEntry.invoice_month == month)
        .order_by(FeeEntry.id)
    )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "date",
            "order_id",
            "item",
            "recipient",
            "qty_received",
            "unit",
            "unit_price",
            "food_value",
            "fee_pct",
            "fee",
            "paid_at",
        ]  # fmt: skip
    )
    for fee, order, listing, recipient in (await db.execute(q)).all():
        received = order.received_at or fee.created_at
        w.writerow(
            csv_safe(c)
            for c in [
                received.astimezone(DHAKA).date().isoformat(),
                order.id,
                listing.title_bn,
                recipient,
                order.qty_received,
                listing.unit,
                order.unit_price,
                fee.food_value,
                fee.fee_pct,
                fee.fee_amount,
                fee.paid_at.astimezone(DHAKA).isoformat() if fee.paid_at else "",
            ]  # fmt: skip
        )
    # BOM so Excel opens Bangla text as UTF-8.
    return Response(
        "﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="udbritto-{month}.csv"'},
    )


@router.get("/fees/invoices")
async def my_invoices(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[InvoiceOut]:
    if user.org_id is None:
        return []
    return await invoice_totals(db, FeeEntry.org_id == user.org_id)


@router.get("/fees/invoices/{month}/csv")
async def my_invoice_csv(
    month: Month, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> Response:
    if user.org_id is None:
        raise HTTPException(404, "not_found")
    return await invoice_csv(db, user.org_id, month)


async def impact(db: AsyncSession, org_id: uuid.UUID | None) -> ImpactOut:
    s = get_settings()
    delivered = [Order.status.in_(("completed", "resolved")), Order.qty_received > 0]
    partner: Any
    if org_id is None:
        partner = Order.recipient_org_id
    else:
        delivered.append(or_(Order.recipient_org_id == org_id, Listing.org_id == org_id))
        partner = case((Listing.org_id == org_id, Order.recipient_org_id), else_=Listing.org_id)
    base = select().select_from(Order).join(Listing, Listing.id == Order.listing_id)
    rows = await db.execute(
        base.add_columns(Listing.unit, Order.unit_price, func.sum(Order.qty_received), func.count())
        .where(*delivered)
        .group_by(Listing.unit, Order.unit_price)
    )
    orgs = await db.scalar(base.add_columns(func.count(distinct(partner))).where(*delivered))

    value = {"portion": s.impact_taka_per_portion, "kg": s.impact_taka_per_kg}
    qty = {"portion": 0.0, "kg": 0.0, "pcs": 0.0, "pack": 0.0}
    orders = paid = saved = 0.0
    for unit, price, q, n in rows.all():
        qty[unit] += q
        orders += n
        paid += q * price
        saved += q * max(value.get(unit, price) - price, 0)  # pcs/packs: no estimate, 0 saved
    food_kg = qty["kg"] + qty["portion"] * s.impact_kg_per_portion
    return ImpactOut(
        orders=int(orders),
        meals=qty["portion"],
        kg=qty["kg"],
        items=qty["pcs"] + qty["pack"],
        taka_paid=round(paid),
        taka_saved=round(saved),
        co2e_kg=round(food_kg * s.impact_co2e_per_kg),
        orgs=orgs or 0,
    )


@router.get("/impact")
async def platform_impact(db: AsyncSession = Depends(get_session)) -> ImpactOut:
    """Public: platform-wide totals, no names. For sponsors and the landing page."""
    return await impact(db, None)


@router.get("/impact/me")
async def my_impact(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> ImpactOut:
    if user.org_id is None:
        return ImpactOut(
            orders=0, meals=0, kg=0, items=0, taka_paid=0, taka_saved=0, co2e_kg=0, orgs=0
        )
    return await impact(db, user.org_id)
