"""Monthly fee invoices and impact numbers (PLAN Phase 8)."""

import csv
import io
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import StringConstraints
from sqlalchemy import ColumnElement, and_, case, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user
from app.models import FeeEntry, Invoice, Listing, Order, Org, User
from app.schemas.fees import ImpactMeOut, ImpactMonth, ImpactOut, InvoiceOut
from app.services.fees import OVERDUE_AFTER, csv_safe, taka
from app.services.safety_rules import DHAKA

router = APIRouter(tags=["fees"])

Month = Annotated[str, StringConstraints(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]


async def invoice_totals(db: AsyncSession, *where: ColumnElement[bool]) -> list[InvoiceOut]:
    """Ledger totals per restaurant and month, with the issued invoice (if any) for each."""
    q = (
        select(
            FeeEntry.org_id,
            Org.name_bn,
            FeeEntry.invoice_month,
            func.count(),
            func.sum(FeeEntry.food_value),
            func.sum(FeeEntry.fee_amount),
            Invoice,
        )
        .join(Org, Org.id == FeeEntry.org_id)
        .outerjoin(
            Invoice,
            and_(Invoice.org_id == FeeEntry.org_id, Invoice.month == FeeEntry.invoice_month),
        )
        .where(*where)
        .group_by(FeeEntry.org_id, Org.name_bn, FeeEntry.invoice_month, Invoice.id)
        .order_by(FeeEntry.invoice_month.desc(), Org.name_bn)
    )
    late = datetime.now(UTC) - OVERDUE_AFTER
    return [
        InvoiceOut(
            id=inv.id if inv else None,
            org_id=org_id,
            org_name_bn=name,
            month=month,
            orders=n,
            food_value=value,
            fee_amount=fee,
            status=inv.status if inv else "open",
            issued_at=inv.issued_at if inv else None,
            paid_at=inv.paid_at if inv else None,
            paid_ref=inv.paid_ref if inv else None,
            voided_reason=inv.voided_reason if inv else None,
            overdue=bool(inv and inv.status == "issued" and inv.issued_at and inv.issued_at < late),
        )
        for org_id, name, month, n, value, fee, inv in (await db.execute(q)).all()
    ]


async def invoice_csv(db: AsyncSession, org_id: uuid.UUID, month: str) -> Response:
    q = (
        select(FeeEntry, Order, Org.name_bn)
        .join(Order, Order.id == FeeEntry.order_id)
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
    for fee, order, recipient in (await db.execute(q)).all():
        received = order.received_at or fee.created_at
        w.writerow(
            csv_safe(c)
            for c in [
                received.astimezone(DHAKA).date().isoformat(),
                order.id,
                order.title_snapshot,
                recipient,
                order.qty_received,
                order.unit_snapshot,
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


def _manager(user: User) -> uuid.UUID:
    if user.org_id is None:
        raise HTTPException(404, "not_found")
    if user.role != "manager":
        raise HTTPException(403, "manager_only")  # fees are the managers' business
    return user.org_id


@router.get("/fees/invoices")
async def my_invoices(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> list[InvoiceOut]:
    return await invoice_totals(db, FeeEntry.org_id == _manager(user))


@router.get("/fees/invoices/{month}/csv")
async def my_invoice_csv(
    month: Month, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> Response:
    return await invoice_csv(db, _manager(user), month)


def _delivered(org_id: uuid.UUID | None) -> list[ColumnElement[bool]]:
    where = [Order.status.in_(("completed", "resolved")), Order.qty_received > 0]
    if org_id is not None:
        where.append(or_(Order.recipient_org_id == org_id, Listing.org_id == org_id))
    return where


def _sum(rows: Any) -> tuple[int, dict[str, Decimal], Decimal, Decimal]:
    """(orders, qty per unit, taka paid, taka saved) from (unit, price, qty, count) rows.
    Decimal throughout: no float drift in money."""
    s = get_settings()
    value = {"portion": s.impact_taka_per_portion, "kg": s.impact_taka_per_kg}
    qty = dict.fromkeys(("portion", "kg", "pcs", "pack"), Decimal(0))
    orders, paid, saved = 0, Decimal(0), Decimal(0)
    for unit, price, q, n in rows:
        qty[unit] += q
        orders += n
        paid += q * price
        saved += q * max(value.get(unit, price) - price, 0)  # pcs/packs: no estimate, 0 saved
    return orders, qty, paid, saved


def _kg(qty: dict[str, Decimal]) -> Decimal:
    return qty["kg"] + qty["portion"] * Decimal(str(get_settings().impact_kg_per_portion))


def _co2e(qty: dict[str, Decimal]) -> int:
    return taka(_kg(qty) * Decimal(str(get_settings().impact_co2e_per_kg)))


async def impact(db: AsyncSession, org_id: uuid.UUID | None) -> ImpactOut:
    partner: Any
    if org_id is None:
        partner = Order.recipient_org_id
    else:
        partner = case((Listing.org_id == org_id, Order.recipient_org_id), else_=Listing.org_id)
    base = select().select_from(Order).join(Listing, Listing.id == Order.listing_id)
    rows = await db.execute(
        base.add_columns(
            Order.unit_snapshot, Order.unit_price, func.sum(Order.qty_received), func.count()
        )
        .where(*_delivered(org_id))
        .group_by(Order.unit_snapshot, Order.unit_price)
    )
    orgs = await db.scalar(
        base.add_columns(func.count(distinct(partner))).where(*_delivered(org_id))
    )
    orders, qty, paid, saved = _sum(rows.all())
    return ImpactOut(
        orders=orders,
        meals=qty["portion"],
        kg=qty["kg"],
        items=qty["pcs"] + qty["pack"],
        taka_paid=taka(paid),
        taka_saved=taka(saved),
        co2e_kg=_co2e(qty),
        orgs=orgs or 0,
    )


IMPACT_TTL = 60.0
_impact_cache: dict[str, tuple[float, ImpactOut]] = {}


@router.get("/impact")
async def platform_impact(db: AsyncSession = Depends(get_session)) -> ImpactOut:
    """Public: platform-wide totals, no names. For sponsors and the landing page.
    shortcut: per-instance cache, move to a materialized view when >1 instance."""
    hit = _impact_cache.get("all")
    if hit and time.monotonic() - hit[0] < IMPACT_TTL:
        return hit[1]
    out = await impact(db, None)
    _impact_cache["all"] = (time.monotonic(), out)
    return out


@router.get("/impact/me")
async def my_impact(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> ImpactMeOut:
    if user.org_id is None:
        zero = ImpactOut(
            orders=0, meals=0, kg=0, items=0, taka_paid=0, taka_saved=0, co2e_kg=0, orgs=0
        )
        return ImpactMeOut(**zero.model_dump(), by_month=[])
    month = func.to_char(func.timezone("Asia/Dhaka", Order.received_at), "YYYY-MM")
    rows = await db.execute(
        select(
            month,
            Order.unit_snapshot,
            Order.unit_price,
            func.sum(Order.qty_received),
            func.count(),
        )
        .join(Listing, Listing.id == Order.listing_id)
        .where(
            *_delivered(user.org_id), Order.received_at >= datetime.now(UTC) - timedelta(days=366)
        )
        .group_by(month, Order.unit_snapshot, Order.unit_price)
    )
    by: dict[str, list[Any]] = {}
    for m, *rest in rows.all():
        by.setdefault(m, []).append(rest)
    by_month = []
    for m in sorted(by)[-12:]:
        orders, qty, _, _ = _sum(by[m])
        by_month.append(
            ImpactMonth(
                month=m, orders=orders, meals=qty["portion"], kg=qty["kg"], co2e_kg=_co2e(qty)
            )
        )
    total = await impact(db, user.org_id)
    return ImpactMeOut(**total.model_dump(), by_month=by_month)
