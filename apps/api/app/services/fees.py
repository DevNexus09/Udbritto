"""Platform fee ledger (PLAN Phase 8). Payment happens off-platform; this only records it."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import FeeEntry, Invoice, Listing, Order
from app.services.notify import enqueue, send_queued
from app.services.safety_rules import DHAKA

OVERDUE_AFTER = timedelta(days=15)


def taka(x: Decimal) -> int:
    """Whole taka, half rounded up (৳12.50 -> ৳13), never float-rounded."""
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def fee_math(qty: Decimal | float, unit_price: int, pct: Decimal) -> tuple[int, int]:
    """(food value, fee) in whole taka. Donations (price 0) come out as (0, 0)."""
    value = taka(Decimal(str(qty)) * unit_price)
    return value, taka(value * pct / 100)


async def record_fee(db: AsyncSession, order: Order, listing: Listing, qty: Decimal) -> None:
    """Add the ledger row for a finished sale, billed on `qty` (what actually arrived).

    The caller commits. Donations get no row. Idempotent per order.
    """
    if order.unit_price <= 0:
        return
    pct = get_settings().fee_pct
    value, fee = fee_math(qty, order.unit_price, pct)
    # The current month; if that one is already invoiced (job run early), the next one, so a
    # late fee never changes an issued invoice.
    now = datetime.now(UTC)
    month = month_of(now)
    issued = select(Invoice.id).where(Invoice.org_id == listing.org_id, Invoice.month == month)
    if await db.scalar(issued) is not None:
        month = month_of(now.astimezone(DHAKA).replace(day=1) + timedelta(days=32))
    await db.execute(
        insert(FeeEntry)
        .values(
            order_id=order.id,
            org_id=listing.org_id,
            food_value=value,
            fee_pct=pct,
            fee_amount=fee,
            invoice_month=month,
        )
        .on_conflict_do_nothing(index_elements=["order_id"])
    )


def csv_safe(value: object) -> object:
    """Stop spreadsheet formula injection: text a user typed (titles, org names) that starts
    with a formula character is prefixed with ' so Excel/Sheets show it as text."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def month_of(at: datetime) -> str:
    """YYYY-MM in Dhaka time."""
    return at.astimezone(DHAKA).strftime("%Y-%m")


async def issue_invoices(db: AsyncSession, now: datetime) -> int:
    """Issue last month's invoice to every restaurant that owes a fee, and tell them.
    Idempotent: one invoice per org and month. Commits. Returns invoices issued."""
    first = now.astimezone(DHAKA).replace(day=1)
    month = month_of(first - timedelta(days=1))
    totals = (
        await db.execute(
            select(FeeEntry.org_id, func.sum(FeeEntry.food_value), func.sum(FeeEntry.fee_amount))
            .where(FeeEntry.invoice_month == month)
            .group_by(FeeEntry.org_id)
            .having(func.sum(FeeEntry.fee_amount) > 0)
        )
    ).all()
    if not totals:
        return 0
    rows = [
        {
            "org_id": org_id,
            "month": month,
            "total_food_value": value,
            "total_fee": fee,
            "status": "issued",
            "issued_at": now,
        }
        for org_id, value, fee in totals
    ]
    issued = (
        await db.execute(
            insert(Invoice)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["org_id", "month"])
            .returning(Invoice.org_id, Invoice.total_fee)
        )
    ).all()
    for org_id, fee in issued:
        await enqueue(db, [org_id], "invoice_ready", {"month": month, "fee": fee})
    await db.commit()
    await send_queued(db)
    return len(issued)
