"""Pure calculation functions for the result engine.

This module has NO database or ORM dependencies. All arithmetic uses
``Decimal``; Python's ``round()`` is never used.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Mapping, Optional, Sequence, Union

from .grading import DEFAULT_GRADE_BANDS, GradeBand, lookup_grade
from .rounding import NumberLike, RoundingMode, round_decimal, to_decimal


@dataclass(frozen=True)
class ComponentConfig:
    component_code: str
    max_marks: Decimal
    display_label: str = ""
    display_order: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_marks", to_decimal(self.max_marks))


@dataclass(frozen=True)
class SubjectConfig:
    subject_id: int
    subject_name: str = ""
    components: tuple[ComponentConfig, ...] = ()
    pass_percentage: Decimal = Decimal("35")
    grade_bands: tuple[GradeBand, ...] = DEFAULT_GRADE_BANDS
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    decimal_places: int = 2

    def __post_init__(self) -> None:
        object.__setattr__(self, "components", tuple(self.components))
        object.__setattr__(self, "pass_percentage", to_decimal(self.pass_percentage))
        object.__setattr__(self, "grade_bands", tuple(self.grade_bands))


@dataclass(frozen=True)
class ExamOverallConfig:
    grade_bands: tuple[GradeBand, ...] = DEFAULT_GRADE_BANDS
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    decimal_places: int = 2
    rank_incomplete: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "grade_bands", tuple(self.grade_bands))


@dataclass(frozen=True)
class RankConfig:
    rank_incomplete: bool = False


@dataclass(frozen=True)
class SubjectResult:
    subject_id: int
    marks_obtained: Optional[Decimal]
    total_marks: Decimal
    percentage: Optional[Decimal]
    exact_percentage: Optional[Decimal]
    grade: Optional[str]
    status: str  # "PASS" | "FAIL" | "INCOMPLETE"


@dataclass(frozen=True)
class ExamOverallResult:
    total_obtained: Optional[Decimal]
    total_max: Decimal
    percentage: Optional[Decimal]
    exact_percentage: Optional[Decimal]
    grade: Optional[str]
    result_status: str  # "PASS" | "FAIL" | "INCOMPLETE"


@dataclass(frozen=True)
class StudentOverallEntry:
    student_id: int
    overall: ExamOverallResult


def compute_subject(
    parts: Union[Mapping[str, Optional[NumberLike]], Iterable[tuple[str, Optional[NumberLike]]]],
    config: SubjectConfig,
) -> SubjectResult:
    """Compute marks, percentage, grade, and pass/fail/incomplete for one subject.

    - ``marks_obtained`` is the sum of entered parts (``None`` if no parts entered).
    - ``total_marks`` is the sum of all configured component ``max_marks``.
    - If any configured component is missing or ``None``, the subject is
      ``INCOMPLETE`` with ``grade=None``.
    - Grade and pass/fail are evaluated on the exact (unrounded) Decimal
      percentage so that display rounding never changes a grade or pass/fail
      boundary. The displayed ``percentage`` is rounded to ``config.decimal_places``.
    """
    parts_map: dict[str, Optional[NumberLike]] = (
        dict(parts) if not isinstance(parts, Mapping) else dict(parts)
    )

    total_marks = sum(
        (c.max_marks for c in config.components),
        Decimal("0"),
    )

    if not config.components:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=None,
            total_marks=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            status="INCOMPLETE",
        )

    entered_values: list[Decimal] = []
    for comp in config.components:
        raw = parts_map.get(comp.component_code)
        if raw is not None:
            entered_values.append(to_decimal(raw))

    if not entered_values:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=None,
            total_marks=round_decimal(total_marks, config.decimal_places, config.rounding_mode),
            percentage=None,
            exact_percentage=None,
            grade=None,
            status="INCOMPLETE",
        )

    marks_obtained = sum(entered_values, Decimal("0"))
    rounded_obtained = round_decimal(marks_obtained, config.decimal_places, config.rounding_mode)
    rounded_max = round_decimal(total_marks, config.decimal_places, config.rounding_mode)

    if total_marks > 0:
        # Grade and pass/fail are evaluated on the exact (unrounded) Decimal
        # percentage; displayed percentage is rounded to 2 decimal places.
        exact_pct = (marks_obtained * Decimal("100")) / total_marks
        display_pct = round_decimal(exact_pct, config.decimal_places, config.rounding_mode)
    else:
        exact_pct = None
        display_pct = None

    is_complete = len(entered_values) == len(config.components)
    if not is_complete or exact_pct is None:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=rounded_obtained,
            total_marks=rounded_max,
            percentage=display_pct,
            exact_percentage=exact_pct,
            grade=None,
            status="INCOMPLETE",
        )

    grade = lookup_grade(exact_pct, config.grade_bands)
    status = "PASS" if exact_pct >= config.pass_percentage else "FAIL"

    return SubjectResult(
        subject_id=config.subject_id,
        marks_obtained=rounded_obtained,
        total_marks=rounded_max,
        percentage=display_pct,
        exact_percentage=exact_pct,
        grade=grade,
        status=status,
    )


def compute_exam_overall(
    subjects: Sequence[SubjectResult],
    config: Optional[ExamOverallConfig] = None,
) -> ExamOverallResult:
    """Compute overall exam totals, percentage, grade, and result_status.

    - ``total_max`` is the sum of ``total_marks`` across ALL configured subjects.
    - If any configured subject is ``INCOMPLETE`` (or no subjects are configured),
      ``result_status`` is ``INCOMPLETE`` and ``grade`` is ``None``.
    - If any subject has ``status == "FAIL"``, ``result_status`` is ``FAIL``.
    - Grade is looked up on the exact (unrounded) Decimal overall percentage;
      displayed percentage is rounded to ``config.decimal_places``.
    """
    cfg = config or ExamOverallConfig()

    total_max = sum((s.total_marks for s in subjects), Decimal("0"))
    rounded_max = round_decimal(total_max, cfg.decimal_places, cfg.rounding_mode)

    entered_subjects = [s for s in subjects if s.marks_obtained is not None]
    if not subjects or not entered_subjects:
        return ExamOverallResult(
            total_obtained=None,
            total_max=rounded_max,
            percentage=None,
            exact_percentage=None,
            grade=None,
            result_status="INCOMPLETE",
        )

    total_obtained = sum((s.marks_obtained for s in entered_subjects if s.marks_obtained is not None), Decimal("0"))
    rounded_obtained = round_decimal(total_obtained, cfg.decimal_places, cfg.rounding_mode)

    if total_max > 0:
        # Grade is looked up on the exact (unrounded) Decimal percentage;
        # displayed percentage is rounded to 2 decimal places.
        exact_pct = (total_obtained * Decimal("100")) / total_max
        display_pct = round_decimal(exact_pct, cfg.decimal_places, cfg.rounding_mode)
    else:
        exact_pct = None
        display_pct = None

    all_complete = all(s.status != "INCOMPLETE" for s in subjects)
    if not all_complete or exact_pct is None:
        return ExamOverallResult(
            total_obtained=rounded_obtained,
            total_max=rounded_max,
            percentage=display_pct,
            exact_percentage=exact_pct,
            grade=None,
            result_status="INCOMPLETE",
        )

    any_failed = any(s.status == "FAIL" for s in subjects)
    result_status = "FAIL" if any_failed else "PASS"
    grade = lookup_grade(exact_pct, cfg.grade_bands)

    return ExamOverallResult(
        total_obtained=rounded_obtained,
        total_max=rounded_max,
        percentage=display_pct,
        exact_percentage=exact_pct,
        grade=grade,
        result_status=result_status,
    )


def compute_rank(
    students: Sequence[StudentOverallEntry],
    config: Optional[RankConfig] = None,
) -> dict[int, Optional[int]]:
    """Rank students by exact percentage descending (standard competition ranking).

    Ties share the same rank (e.g. 1, 2, 2, 4). Failed students are ranked.
    Incomplete students receive ``rank=None`` unless ``config.rank_incomplete``
    is True.
    """
    cfg = config or RankConfig()
    ranks: dict[int, Optional[int]] = {entry.student_id: None for entry in students}

    eligible: list[tuple[int, Decimal]] = []
    for entry in students:
        ov = entry.overall
        if ov.exact_percentage is None:
            continue
        if not cfg.rank_incomplete and ov.result_status == "INCOMPLETE":
            continue
        eligible.append((entry.student_id, ov.exact_percentage))

    eligible.sort(key=lambda item: item[1], reverse=True)

    current_rank = 1
    for idx, (student_id, pct) in enumerate(eligible):
        if idx > 0 and pct < eligible[idx - 1][1]:
            current_rank = idx + 1
        ranks[student_id] = current_rank

    return ranks
