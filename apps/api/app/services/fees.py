"""Platform fee ledger (PLAN Phase 8). Payment happens off-platform; this only records it."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import FeeEntry, Listing, Order
from app.services.safety_rules import DHAKA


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
    month = datetime.now(UTC).astimezone(DHAKA).strftime("%Y-%m")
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
