"""Decimal rounding helpers for the result engine.

All marks, percentages, and totals use ``Decimal`` with explicit rounding
modes. Never use Python's built-in ``round()`` on marks.
"""
from __future__ import annotations

from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_DOWN,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_UP,
)
from enum import Enum
from typing import Union

NumberLike = Union[Decimal, int, float, str]


class RoundingMode(str, Enum):
    HALF_UP = "HALF_UP"
    HALF_EVEN = "HALF_EVEN"
    UP = "UP"
    DOWN = "DOWN"


_ROUNDING_MAP = {
    RoundingMode.HALF_UP: ROUND_HALF_UP,
    RoundingMode.HALF_EVEN: ROUND_HALF_EVEN,
    RoundingMode.UP: ROUND_UP,
    RoundingMode.DOWN: ROUND_DOWN,
}


def to_decimal(value: NumberLike) -> Decimal:
    """Convert a numeric value to ``Decimal`` without binary float artifacts."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal value: {value!r}") from exc
    raise TypeError(f"Unsupported numeric type: {type(value).__name__}")


def round_decimal(
    value: NumberLike,
    places: int = 2,
    mode: Union[RoundingMode, str] = RoundingMode.HALF_UP,
) -> Decimal:
    """Round ``value`` to ``places`` decimal places using the given ``mode``.

    Defaults to Excel-style ``HALF_UP`` to 2 decimal places.
    """
    if places < 0:
        raise ValueError("places must be non-negative")
    dec = to_decimal(value)
    rm = RoundingMode(mode) if not isinstance(mode, RoundingMode) else mode
    quant = Decimal("1") if places == 0 else Decimal("1." + ("0" * places))
    return dec.quantize(quant, rounding=_ROUNDING_MAP[rm])
