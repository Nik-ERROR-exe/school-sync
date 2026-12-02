"""Pure grade lookup from configurable grade bands."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Optional

from .rounding import NumberLike, to_decimal


@dataclass(frozen=True)
class GradeBand:
    """A single grade tier defined by an inclusive minimum percentage."""

    grade: str
    min_percentage: Decimal
    max_percentage: Optional[Decimal] = None


DEFAULT_GRADE_BANDS: tuple[GradeBand, ...] = (
    GradeBand(grade="A1", min_percentage=Decimal("91")),
    GradeBand(grade="A2", min_percentage=Decimal("81")),
    GradeBand(grade="B1", min_percentage=Decimal("71")),
    GradeBand(grade="B2", min_percentage=Decimal("61")),
    GradeBand(grade="C1", min_percentage=Decimal("51")),
    GradeBand(grade="C2", min_percentage=Decimal("41")),
    GradeBand(grade="D", min_percentage=Decimal("0")),
)


def lookup_grade(
    percentage: NumberLike,
    bands: Optional[Iterable[GradeBand]] = None,
) -> str:
    """Return the grade label for ``percentage`` from ``bands``.

    Evaluates bands from highest ``min_percentage`` to lowest. If ``bands`` is
    omitted, ``DEFAULT_GRADE_BANDS`` is used.
    """
    pct = to_decimal(percentage)
    band_list = list(bands) if bands is not None else list(DEFAULT_GRADE_BANDS)
    if not band_list:
        raise ValueError("At least one GradeBand is required")

    ordered = sorted(band_list, key=lambda b: b.min_percentage, reverse=True)
    for band in ordered:
        if pct >= band.min_percentage:
            if band.max_percentage is None or pct <= band.max_percentage:
                return band.grade
    return ordered[-1].grade
