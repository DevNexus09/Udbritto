"""Unit-aware quantities (PLAN X6/L1): whole portions/pieces/packs, kg in 0.5 steps.

Stored as Numeric(10,1); Pydantic models take `Decimal` and serialize quantities as JSON numbers.
"""

from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException

UNIT_STEP: dict[str, Decimal] = {
    "portion": Decimal(1),
    "pcs": Decimal(1),
    "pack": Decimal(1),
    "kg": Decimal("0.5"),
}
MAX_QTY = Decimal(100_000)


def valid_qty(unit: str, qty: Decimal, allow_zero: bool = False) -> bool:
    step = UNIT_STEP[unit]
    low = Decimal(0) if allow_zero else step
    return low <= qty <= MAX_QTY and qty % step == 0


def check_qty(unit: str, qty: Decimal, allow_zero: bool = False) -> None:
    """422 `qty_step_invalid` unless `qty` is a whole number of the unit's steps."""
    if not valid_qty(unit, qty, allow_zero):
        raise HTTPException(422, "qty_step_invalid")


def to_step(unit: str, qty: Decimal) -> Decimal:
    """Nearest multiple of the unit's step (half up)."""
    step = UNIT_STEP[unit]
    return (qty / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
