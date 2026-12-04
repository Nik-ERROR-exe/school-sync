"""Pure grade lookup from data-driven grading scales and bands."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Optional

from .rounding import NumberLike, to_decimal


@dataclass(frozen=True)
class GradeBand:
    """A single grade tier defined by an inclusive minimum threshold."""

    grade: str
    min_value: Decimal
    max_value: Optional[Decimal] = None
    remark: Optional[str] = None
    grade_point: Optional[Decimal] = None
    is_fail: bool = False
    sort_order: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "min_value", to_decimal(self.min_value))
        if self.max_value is not None:
            object.__setattr__(self, "max_value", to_decimal(self.max_value))
        if self.grade_point is not None:
            object.__setattr__(self, "grade_point", to_decimal(self.grade_point))


@dataclass(frozen=True)
class GradingScaleConfig:
    """A named grading scale (PERCENT or MARKS based) with ordered bands."""

    id: Optional[int]
    name: str
    basis: str = "PERCENT"  # "PERCENT" | "MARKS"
    bands: tuple[GradeBand, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "bands", tuple(self.bands))


def lookup_grade_band(
    value: NumberLike,
    bands: Iterable[GradeBand],
) -> GradeBand:
    """Return the matching ``GradeBand`` for ``value`` from ``bands``.

    Evaluates bands from highest ``min_value`` to lowest.
    """
    val = to_decimal(value)
    band_list = list(bands)
    if not band_list:
        raise ValueError("At least one GradeBand is required")

    ordered = sorted(band_list, key=lambda b: b.min_value, reverse=True)
    for band in ordered:
        if val >= band.min_value:
            if band.max_value is None or val <= band.max_value:
                return band
    return ordered[-1]


def lookup_grade(
    value: NumberLike,
    bands: Iterable[GradeBand],
) -> str:
    """Return the grade label for ``value`` from ``bands``."""
    return lookup_grade_band(value, bands).grade
