"""Pure calculation functions for the result engine.

This module has NO database or ORM dependencies. All arithmetic uses
``Decimal``; Python's ``round()`` is never used.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Mapping, Optional, Sequence, Union

from .grading import GradeBand, GradingScaleConfig, lookup_grade_band
from .rounding import NumberLike, RoundingMode, round_decimal, to_decimal

MARK_STATUS_ENTERED = "ENTERED"
MARK_STATUS_ABSENT = "ABSENT"
MARK_STATUS_EXEMPT = "EXEMPT"
MARK_STATUS_NOT_ENTERED = "NOT_ENTERED"


@dataclass(frozen=True)
class ComponentMarkInput:
    """Input mark for a single component, carrying explicit mark_status."""

    marks_obtained: Optional[NumberLike] = None
    mark_status: str = MARK_STATUS_ENTERED


@dataclass(frozen=True)
class ComponentConfig:
    component_code: str
    max_marks: Decimal
    display_label: str = ""
    display_order: int = 0
    counted_max: Optional[Decimal] = None
    pass_min: Optional[Decimal] = None
    include_in_total: bool = True
    include_in_pass: bool = True
    is_required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_marks", to_decimal(self.max_marks))
        if self.counted_max is not None:
            object.__setattr__(self, "counted_max", to_decimal(self.counted_max))
        if self.pass_min is not None:
            object.__setattr__(self, "pass_min", to_decimal(self.pass_min))

    @property
    def effective_max(self) -> Decimal:
        return self.counted_max if self.counted_max is not None else self.max_marks


@dataclass(frozen=True)
class SubjectConfig:
    subject_id: int
    subject_name: str = ""
    components: tuple[ComponentConfig, ...] = ()
    kind: str = "SCORED"  # "SCORED" | "GRADE_ONLY"
    slot_code: Optional[str] = None
    counts_in_total: bool = True
    max_marks: Optional[Decimal] = None
    pass_percentage: Optional[Decimal] = None
    pass_marks: Optional[Decimal] = None
    counts_in_pass: bool = True
    show_grade: bool = True
    grade_scale: Optional[GradingScaleConfig] = None
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    decimal_places: int = 2
    absent_fails_subject: bool = True
    evaluate_pass_fail: bool = True
    group_id: Optional[int] = None
    display_order: int = 0


@dataclass(frozen=True)
class SubjectGroupConfig:
    group_id: int
    code: str
    name_en: str
    name_mr: Optional[str] = None
    counts_in_total: bool = True
    counts_in_pass: bool = True
    pass_percentage: Optional[Decimal] = None
    pass_marks: Optional[Decimal] = None
    display_order: int = 0
    member_subject_ids: tuple[int, ...] = ()
    grade_scale: Optional[GradingScaleConfig] = None
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    decimal_places: int = 2

    def __post_init__(self) -> None:
        object.__setattr__(self, "member_subject_ids", tuple(self.member_subject_ids))
        if self.pass_percentage is not None:
            object.__setattr__(self, "pass_percentage", to_decimal(self.pass_percentage))
        if self.pass_marks is not None:
            object.__setattr__(self, "pass_marks", to_decimal(self.pass_marks))


@dataclass(frozen=True)
class ExamSourceConfig:
    source_exam_id: int
    source_exam_type_id: int
    weight: Optional[Decimal] = None

    def __post_init__(self) -> None:
        if self.weight is not None:
            object.__setattr__(self, "weight", to_decimal(self.weight))


@dataclass(frozen=True)
class ExamConfig:
    scheme_exam_id: int
    exam_type_id: int
    exam_name: str = ""
    kind: str = "DIRECT"  # "DIRECT" | "DERIVED"
    display_order: int = 0
    method: Optional[str] = None
    normalize_to: Optional[Decimal] = None
    best_of_n: Optional[int] = None
    subject_round_decimals: Optional[int] = None
    subject_round_mode: Optional[RoundingMode] = None
    is_final: bool = False
    show_pass_fail: bool = True
    component_filter: Optional[tuple[str, ...]] = None
    subject_filter: Optional[tuple[int, ...]] = None
    grade_scale: Optional[GradingScaleConfig] = None
    pass_marks: Optional[Decimal] = None
    sources: tuple[ExamSourceConfig, ...] = ()
    components_by_subject: Mapping[int, tuple[ComponentConfig, ...]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "sources", tuple(self.sources))
        if self.normalize_to is not None:
            object.__setattr__(self, "normalize_to", to_decimal(self.normalize_to))
        if self.pass_marks is not None:
            object.__setattr__(self, "pass_marks", to_decimal(self.pass_marks))
        if self.component_filter is not None:
            object.__setattr__(self, "component_filter", tuple(self.component_filter))
        if self.subject_filter is not None:
            object.__setattr__(self, "subject_filter", tuple(self.subject_filter))
        if self.components_by_subject is None:
            object.__setattr__(self, "components_by_subject", {})


@dataclass(frozen=True)
class SchemeConfig:
    id: int
    class_name: str
    academic_year: str
    version: int
    name: Optional[str]
    status: str
    overall_scale: Optional[GradingScaleConfig]
    pass_percent: Decimal
    percent_decimals: int = 2
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    rank_scope: str = "SECTION"  # "SECTION" | "STANDARD"
    rank_basis: str = "PERCENT"  # "PERCENT" | "TOTAL"
    rank_include_failed: bool = True
    missing_source_policy: str = "USE_AVAILABLE"  # "USE_AVAILABLE" | "TREAT_AS_ZERO" | "BLOCK"
    exams: tuple[ExamConfig, ...] = ()
    subjects: tuple[SubjectConfig, ...] = ()
    subject_groups: tuple[SubjectGroupConfig, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "pass_percent", to_decimal(self.pass_percent))
        object.__setattr__(self, "exams", tuple(self.exams))
        object.__setattr__(self, "subjects", tuple(self.subjects))
        object.__setattr__(self, "subject_groups", tuple(self.subject_groups))


@dataclass(frozen=True)
class ExamOverallConfig:
    grade_scale: Optional[GradingScaleConfig] = None
    grade_bands: Optional[tuple[GradeBand, ...]] = None
    rounding_mode: RoundingMode = RoundingMode.HALF_UP
    decimal_places: int = 2
    show_pass_fail: bool = True


@dataclass(frozen=True)
class RankConfig:
    rank_scope: str = "SECTION"  # "SECTION" | "STANDARD"
    rank_basis: str = "PERCENT"  # "PERCENT" | "TOTAL"
    rank_include_failed: bool = True
    rank_incomplete: bool = False


@dataclass(frozen=True)
class SubjectResult:
    subject_id: int
    marks_obtained: Optional[Decimal]
    total_marks: Decimal
    percentage: Optional[Decimal]
    exact_percentage: Optional[Decimal]
    grade: Optional[str]
    status: Optional[str]  # "PASS" | "FAIL" | "INCOMPLETE" | "EXEMPT" | None
    remark: Optional[str] = None
    kind: str = "SCORED"
    counts_in_total: bool = True


@dataclass(frozen=True)
class ExamOverallResult:
    total_obtained: Optional[Decimal]
    total_max: Decimal
    percentage: Optional[Decimal]
    exact_percentage: Optional[Decimal]
    grade: Optional[str]
    result_status: Optional[str]  # "PASS" | "FAIL" | "INCOMPLETE" | None
    remark: Optional[str] = None
    incomplete_reason: Optional[str] = None


@dataclass(frozen=True)
class StudentOverallEntry:
    student_id: int
    overall: ExamOverallResult
    section_id: Optional[int] = None


def _normalize_part_input(
    raw: Union[ComponentMarkInput, Optional[NumberLike]],
) -> ComponentMarkInput:
    if isinstance(raw, ComponentMarkInput):
        return raw
    if raw is None:
        return ComponentMarkInput(marks_obtained=None, mark_status=MARK_STATUS_NOT_ENTERED)
    return ComponentMarkInput(marks_obtained=raw, mark_status=MARK_STATUS_ENTERED)


def _lookup_scale(
    scale: Optional[GradingScaleConfig],
    exact_pct: Optional[Decimal],
    marks_obtained: Optional[Decimal],
) -> tuple[Optional[str], Optional[str], bool]:
    if scale is None or not scale.bands:
        return None, None, False
    val = marks_obtained if scale.basis == "MARKS" else exact_pct
    if val is None:
        return None, None, False
    band = lookup_grade_band(val, scale.bands)
    return band.grade, band.remark, band.is_fail


def compute_subject(
    parts: Union[
        Mapping[str, Union[ComponentMarkInput, Optional[NumberLike]]],
        Iterable[tuple[str, Union[ComponentMarkInput, Optional[NumberLike]]]],
    ],
    config: SubjectConfig,
) -> SubjectResult:
    """Compute marks, percentage, grade, remark, and status for one subject.

    - Respects ``mark_status``: ``ENTERED``, ``ABSENT``, ``EXEMPT``, ``NOT_ENTERED``.
    - ``EXEMPT`` parts are excluded from both ``marks_obtained`` and ``total_marks``.
    - ``ABSENT`` parts count as ``0`` marks and fail the subject when
      ``config.absent_fails_subject`` and ``comp.include_in_pass`` are True.
    - ``include_in_total`` controls whether a part contributes to subject totals.
    - ``include_in_pass`` + ``pass_min`` enforces part-level pass minimums.
    - Grade and pass/fail are evaluated on the exact (unrounded) Decimal
      percentage so that display rounding never changes a grade or pass/fail
      boundary. The displayed ``percentage`` is rounded to ``config.decimal_places``.
    """
    raw_map = dict(parts) if not isinstance(parts, Mapping) else dict(parts)

    if not config.components:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=None,
            total_marks=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind=config.kind,
            counts_in_total=config.counts_in_total,
        )

    total_marks = Decimal("0")
    marks_obtained = Decimal("0")
    has_any_non_exempt = False
    has_any_scored_input = False
    missing_required = False
    failed_part = False

    for comp in config.components:
        entry = _normalize_part_input(raw_map.get(comp.component_code))
        status = entry.mark_status

        if status == MARK_STATUS_EXEMPT:
            continue

        has_any_non_exempt = True
        if comp.include_in_total:
            total_marks += comp.effective_max

        if status == MARK_STATUS_NOT_ENTERED or (
            status == MARK_STATUS_ENTERED and entry.marks_obtained is None
        ):
            if comp.is_required:
                missing_required = True
            continue

        has_any_scored_input = True
        if status == MARK_STATUS_ABSENT:
            part_marks = Decimal("0")
            if comp.include_in_pass and config.absent_fails_subject:
                failed_part = True
        else:
            part_marks = to_decimal(entry.marks_obtained)  # type: ignore[arg-type]
            if comp.include_in_pass and comp.pass_min is not None and part_marks < comp.pass_min:
                failed_part = True

        if comp.include_in_total:
            marks_obtained += part_marks

    if not has_any_non_exempt:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=None,
            total_marks=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="EXEMPT",
            kind=config.kind,
            counts_in_total=config.counts_in_total,
        )

    rounded_max = round_decimal(total_marks, config.decimal_places, config.rounding_mode)

    if not has_any_scored_input:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=None,
            total_marks=rounded_max,
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind=config.kind,
            counts_in_total=config.counts_in_total,
        )

    rounded_obtained = round_decimal(marks_obtained, config.decimal_places, config.rounding_mode)
    if total_marks > 0:
        # Grade and pass/fail are evaluated on the exact (unrounded) Decimal
        # percentage; displayed percentage is rounded to configured decimals.
        exact_pct = (marks_obtained * Decimal("100")) / total_marks
        display_pct = round_decimal(exact_pct, config.decimal_places, config.rounding_mode)
    else:
        exact_pct = None
        display_pct = None

    if missing_required:
        return SubjectResult(
            subject_id=config.subject_id,
            marks_obtained=rounded_obtained,
            total_marks=rounded_max,
            percentage=display_pct,
            exact_percentage=exact_pct,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind=config.kind,
            counts_in_total=config.counts_in_total,
        )

    if not config.evaluate_pass_fail:
        # Subject grades (and subject-level scales) are skipped when show_pass_fail = false
        # (used for Unit Test exams, which only report totals, percent, overall grade, and rank).
        grade, remark, band_is_fail = None, None, False
        subj_status: Optional[str] = None
    else:
        grade, remark, band_is_fail = _lookup_scale(config.grade_scale, exact_pct, marks_obtained)
        if config.kind == "GRADE_ONLY" or not config.counts_in_pass:
            subj_status = "PASS"
        else:
            failed_threshold = False
            if config.pass_marks is not None:
                if marks_obtained < config.pass_marks:
                    failed_threshold = True
            elif config.pass_percentage is not None and exact_pct is not None:
                if exact_pct < config.pass_percentage:
                    failed_threshold = True

            subj_status = "FAIL" if (failed_part or failed_threshold or band_is_fail) else "PASS"

    return SubjectResult(
        subject_id=config.subject_id,
        marks_obtained=rounded_obtained,
        total_marks=rounded_max,
        percentage=display_pct,
        exact_percentage=exact_pct,
        grade=grade,
        remark=remark,
        status=subj_status,
        kind=config.kind,
        counts_in_total=config.counts_in_total,
    )


def compute_derived_subject(
    source_results: Sequence[tuple[ExamSourceConfig, Optional[SubjectResult]]],
    exam_config: ExamConfig,
    subject_config: SubjectConfig,
    missing_source_policy: str = "USE_AVAILABLE",
) -> SubjectResult:
    """Compute a single subject's result for a DERIVED exam from its sources.

    Applies ``exam_config.subject_round_decimals`` and
    ``exam_config.subject_round_mode`` to the derived subject marks BEFORE
    subjects are summed in ``compute_exam_overall``.
    """
    if not source_results:
        return SubjectResult(
            subject_id=subject_config.subject_id,
            marks_obtained=None,
            total_marks=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind=subject_config.kind,
            counts_in_total=subject_config.counts_in_total,
        )

    available: list[tuple[ExamSourceConfig, SubjectResult]] = []
    any_missing_or_incomplete = False

    for src_cfg, sr in source_results:
        if sr is None or sr.status == "INCOMPLETE" or sr.marks_obtained is None:
            any_missing_or_incomplete = True
            if missing_source_policy == "TREAT_AS_ZERO":
                zero_max = sr.total_marks if sr is not None else Decimal("0")
                available.append(
                    (
                        src_cfg,
                        SubjectResult(
                            subject_id=subject_config.subject_id,
                            marks_obtained=Decimal("0"),
                            total_marks=zero_max,
                            percentage=Decimal("0"),
                            exact_percentage=Decimal("0"),
                            grade=None,
                            status="FAIL",
                            kind=subject_config.kind,
                            counts_in_total=subject_config.counts_in_total,
                        ),
                    )
                )
        elif sr.status == "EXEMPT":
            continue
        else:
            available.append((src_cfg, sr))

    if missing_source_policy == "BLOCK" and any_missing_or_incomplete:
        max_sum = sum((sr.total_marks for _, sr in available), Decimal("0"))
        return SubjectResult(
            subject_id=subject_config.subject_id,
            marks_obtained=None,
            total_marks=max_sum,
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind=subject_config.kind,
            counts_in_total=subject_config.counts_in_total,
        )

    if not available:
        return SubjectResult(
            subject_id=subject_config.subject_id,
            marks_obtained=None,
            total_marks=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind=subject_config.kind,
            counts_in_total=subject_config.counts_in_total,
        )

    method = exam_config.method or "AVERAGE_MARKS"
    round_dec = (
        exam_config.subject_round_decimals
        if exam_config.subject_round_decimals is not None
        else subject_config.decimal_places
    )
    round_mode = (
        exam_config.subject_round_mode
        if exam_config.subject_round_mode is not None
        else subject_config.rounding_mode
    )

    count = Decimal(len(available))
    derived_marks: Decimal
    derived_max: Decimal

    if method == "SUM_MARKS":
        derived_marks = sum((sr.marks_obtained for _, sr in available if sr.marks_obtained is not None), Decimal("0"))
        derived_max = sum((sr.total_marks for _, sr in available), Decimal("0"))
    elif method == "AVERAGE_MARKS":
        derived_marks = sum((sr.marks_obtained for _, sr in available if sr.marks_obtained is not None), Decimal("0")) / count
        derived_max = sum((sr.total_marks for _, sr in available), Decimal("0")) / count
    elif method == "NORMALIZED_AVERAGE":
        norm_to = exam_config.normalize_to or Decimal("100")
        scaled = [
            ((sr.marks_obtained or Decimal("0")) * norm_to / sr.total_marks)
            if sr.total_marks > 0
            else Decimal("0")
            for _, sr in available
        ]
        derived_marks = sum(scaled, Decimal("0")) / Decimal(len(scaled))
        derived_max = norm_to
    elif method == "WEIGHTED_PERCENT":
        total_weight = sum((src.weight or Decimal("1") for src, _ in available), Decimal("0"))
        weighted = sum(
            ((sr.exact_percentage or Decimal("0")) * (src.weight or Decimal("1")) for src, sr in available),
            Decimal("0"),
        )
        derived_marks = (weighted / total_weight) if total_weight > 0 else Decimal("0")
        derived_max = Decimal("100")
    elif method == "BEST_OF_N":
        n = exam_config.best_of_n or len(available)
        top = sorted(
            available,
            key=lambda item: item[1].exact_percentage or Decimal("0"),
            reverse=True,
        )[:n]
        derived_marks = sum((sr.marks_obtained for _, sr in top if sr.marks_obtained is not None), Decimal("0")) / Decimal(len(top))
        derived_max = sum((sr.total_marks for _, sr in top), Decimal("0")) / Decimal(len(top))
    elif method == "MAX":
        best = max(available, key=lambda item: item[1].exact_percentage or Decimal("0"))[1]
        derived_marks = best.marks_obtained or Decimal("0")
        derived_max = best.total_marks
    elif method == "LATEST":
        last = available[-1][1]
        derived_marks = last.marks_obtained or Decimal("0")
        derived_max = last.total_marks
    else:
        raise ValueError(f"Unsupported derived exam method: {method!r}")

    # Round each derived subject result BEFORE adding subjects in overall
    rounded_marks = round_decimal(derived_marks, round_dec, round_mode)
    rounded_max = round_decimal(derived_max, round_dec, round_mode)

    if rounded_max > 0:
        exact_pct = (rounded_marks * Decimal("100")) / rounded_max
        display_pct = round_decimal(exact_pct, subject_config.decimal_places, subject_config.rounding_mode)
    else:
        exact_pct = None
        display_pct = None

    grade, remark, band_is_fail = _lookup_scale(subject_config.grade_scale, exact_pct, rounded_marks)
    if not subject_config.evaluate_pass_fail or not exam_config.show_pass_fail:
        status: Optional[str] = None
    elif subject_config.kind == "GRADE_ONLY" or not subject_config.counts_in_pass:
        status = "PASS"
    else:
        failed_threshold = False
        if subject_config.pass_marks is not None:
            if rounded_marks < subject_config.pass_marks:
                failed_threshold = True
        elif subject_config.pass_percentage is not None and exact_pct is not None:
            if exact_pct < subject_config.pass_percentage:
                failed_threshold = True
        status = "FAIL" if (failed_threshold or band_is_fail) else "PASS"

    return SubjectResult(
        subject_id=subject_config.subject_id,
        marks_obtained=rounded_marks,
        total_marks=rounded_max,
        percentage=display_pct,
        exact_percentage=exact_pct,
        grade=grade,
        remark=remark,
        status=status,
        kind=subject_config.kind,
        counts_in_total=subject_config.counts_in_total,
    )


def compute_exam_overall(
    subjects: Sequence[SubjectResult],
    config: Optional[ExamOverallConfig] = None,
) -> ExamOverallResult:
    """Compute overall exam totals, percentage, grade, remark, and result_status.

    - Only subjects with ``kind == "SCORED"`` and ``counts_in_total == True``
      (and not ``EXEMPT``) contribute to ``total_obtained`` and ``total_max``.
    - If any scored subject is ``INCOMPLETE`` (or no scored subjects exist),
      ``result_status`` is ``INCOMPLETE`` and ``grade`` is ``None``.
    - If any subject (including ``GRADE_ONLY``) has ``status == "FAIL"``,
      ``result_status`` is ``FAIL``.
    """
    cfg = config or ExamOverallConfig()
    scale = cfg.grade_scale
    if scale is None and cfg.grade_bands:
        scale = GradingScaleConfig(id=None, name="inline", basis="PERCENT", bands=cfg.grade_bands)

    scored_subjects = [
        s for s in subjects if s.kind == "SCORED" and s.counts_in_total and s.status != "EXEMPT"
    ]

    total_max = sum((s.total_marks for s in scored_subjects), Decimal("0"))
    rounded_max = round_decimal(total_max, cfg.decimal_places, cfg.rounding_mode)

    entered_subjects = [s for s in scored_subjects if s.marks_obtained is not None]
    if not scored_subjects or not entered_subjects:
        return ExamOverallResult(
            total_obtained=None,
            total_max=rounded_max,
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            result_status=None if not cfg.show_pass_fail else "INCOMPLETE",
        )

    total_obtained = sum(
        (s.marks_obtained for s in entered_subjects if s.marks_obtained is not None),
        Decimal("0"),
    )
    rounded_obtained = round_decimal(total_obtained, cfg.decimal_places, cfg.rounding_mode)

    if total_max > 0:
        # Grade is looked up on the exact (unrounded) Decimal percentage;
        # displayed percentage is rounded to configured decimal places.
        exact_pct = (total_obtained * Decimal("100")) / total_max
        display_pct = round_decimal(exact_pct, cfg.decimal_places, cfg.rounding_mode)
    else:
        exact_pct = None
        display_pct = None

    all_complete = all(s.status != "INCOMPLETE" for s in scored_subjects)
    if not all_complete or exact_pct is None:
        return ExamOverallResult(
            total_obtained=rounded_obtained,
            total_max=rounded_max,
            percentage=display_pct,
            exact_percentage=exact_pct,
            grade=None,
            remark=None,
            result_status=None if not cfg.show_pass_fail else "INCOMPLETE",
        )

    grade, remark, band_is_fail = _lookup_scale(scale, exact_pct, total_obtained)
    if not cfg.show_pass_fail:
        result_status: Optional[str] = None
    else:
        any_failed = any(
            s.status == "FAIL"
            for s in subjects
            if s.status != "EXEMPT" and s.kind != "GRADE_ONLY"
        )
        result_status = "FAIL" if (any_failed or band_is_fail) else "PASS"

    return ExamOverallResult(
        total_obtained=rounded_obtained,
        total_max=rounded_max,
        percentage=display_pct,
        exact_percentage=exact_pct,
        grade=grade,
        remark=remark,
        result_status=result_status,
    )


def compute_rank(
    students: Sequence[StudentOverallEntry],
    config: Optional[RankConfig] = None,
) -> dict[int, Optional[int]]:
    """Rank students by percentage or total descending (standard competition ranking).

    - Respects ``rank_scope`` (``SECTION`` groups by ``section_id``; ``STANDARD``
      ranks all students together).
    - Respects ``rank_basis`` (``PERCENT`` or ``TOTAL``).
    - Respects ``rank_include_failed`` and ``rank_incomplete``.
    - Ties share the same rank (e.g. 1, 2, 2, 4).
    """
    cfg = config or RankConfig()
    ranks: dict[int, Optional[int]] = {entry.student_id: None for entry in students}

    groups: dict[Optional[int], list[StudentOverallEntry]] = {}
    for entry in students:
        key = entry.section_id if cfg.rank_scope == "SECTION" else None
        groups.setdefault(key, []).append(entry)

    for group_entries in groups.values():
        eligible: list[tuple[int, Decimal]] = []
        for entry in group_entries:
            ov = entry.overall
            if not cfg.rank_incomplete and ov.result_status == "INCOMPLETE":
                continue
            if not cfg.rank_include_failed and ov.result_status == "FAIL":
                continue
            score = ov.total_obtained if cfg.rank_basis == "TOTAL" else ov.exact_percentage
            if score is None:
                continue
            eligible.append((entry.student_id, score))

        eligible.sort(key=lambda item: item[1], reverse=True)

        current_rank = 1
        for idx, (student_id, score) in enumerate(eligible):
            if idx > 0 and score < eligible[idx - 1][1]:
                current_rank = idx + 1
            ranks[student_id] = current_rank

    return ranks


def compute_component_subset_subject(
    parts: Union[
        Mapping[str, Union[ComponentMarkInput, Optional[NumberLike]]],
        Iterable[tuple[str, Union[ComponentMarkInput, Optional[NumberLike]]]],
    ],
    source_components: Sequence[ComponentConfig],
    subset_exam: ExamConfig,
    subject_config: SubjectConfig,
) -> SubjectResult:
    """Recompute a subject using only parts in ``subset_exam.component_filter``.

    Uses ``subset_exam.pass_marks`` (if set) and ``subset_exam.grade_scale``
    (if set) for this derived view.
    """
    allowed = set(subset_exam.component_filter) if subset_exam.component_filter else None
    filtered_comps = tuple(
        c for c in source_components if allowed is None or c.component_code in allowed
    )
    cfg = SubjectConfig(
        subject_id=subject_config.subject_id,
        subject_name=subject_config.subject_name,
        components=filtered_comps,
        kind=subject_config.kind,
        slot_code=subject_config.slot_code,
        counts_in_total=subject_config.counts_in_total,
        counts_in_pass=subject_config.counts_in_pass,
        pass_percentage=subject_config.pass_percentage if subset_exam.pass_marks is None else None,
        pass_marks=subset_exam.pass_marks if subset_exam.pass_marks is not None else subject_config.pass_marks,
        grade_scale=subset_exam.grade_scale or subject_config.grade_scale,
        rounding_mode=subject_config.rounding_mode,
        decimal_places=subject_config.decimal_places,
        absent_fails_subject=subject_config.absent_fails_subject,
        display_order=subject_config.display_order,
    )
    return compute_subject(parts, cfg)


def resolve_student_subjects(
    subjects: Sequence[SubjectConfig],
    enrolled_subject_ids: Optional[Iterable[int]] = None,
    division_subject_ids: Optional[Iterable[int]] = None,
) -> tuple[list[SubjectConfig], Optional[str]]:
    """Resolve slot-grouped alternate subjects for a single student.

    1. Use the student's enrollment if one exists in that slot.
    2. Otherwise use the subject of that slot assigned to the student's division
       in ``class_subjects`` if exactly one exists.
    3. Otherwise return an ``incomplete_reason`` so the overall result is marked
       ``INCOMPLETE``.
    """
    enrolled = set(enrolled_subject_ids) if enrolled_subject_ids is not None else set()
    div_set = set(division_subject_ids) if division_subject_ids is not None else None

    resolved: list[SubjectConfig] = []
    slots: dict[str, list[SubjectConfig]] = {}
    for s in subjects:
        if not s.slot_code:
            if div_set is None or s.subject_id in div_set:
                resolved.append(s)
        else:
            slots.setdefault(s.slot_code, []).append(s)

    for slot_code, candidates in slots.items():
        enrolled_in_slot = [c for c in candidates if c.subject_id in enrolled]
        if len(enrolled_in_slot) == 1:
            resolved.append(enrolled_in_slot[0])
            continue
        if len(enrolled_in_slot) > 1:
            return resolved, f"Multiple enrollments for slot '{slot_code}'."

        if div_set is not None:
            div_in_slot = [c for c in candidates if c.subject_id in div_set]
            if len(div_in_slot) == 1:
                resolved.append(div_in_slot[0])
                continue
            if len(div_in_slot) > 1:
                return resolved, f"Missing enrollment for slot '{slot_code}' (multiple subjects in division)."

        return resolved, f"Missing enrollment for slot '{slot_code}'."

    resolved.sort(key=lambda s: (s.display_order, s.subject_id))
    return resolved, None


def compute_subject_group(
    member_results: Sequence[SubjectResult],
    group_config: SubjectGroupConfig,
    *,
    evaluate_pass_fail: bool = True,
    overall_scale: Optional[GradingScaleConfig] = None,
) -> SubjectResult:
    """Compute marks, percentage, grade, and pass/fail for a subject group.

    - Sums members' marks_obtained and total_marks (skipping EXEMPT members).
    - Incomplete if no active members or any non-exempt member is INCOMPLETE.
    - Pass/fail depends only on group total vs pass_marks / pass_percentage
      (when counts_in_pass is True); a member's ABSENT part counts 0 toward total
      without automatically failing the group.
    """
    non_exempt = [sr for sr in member_results if sr.status != "EXEMPT"]
    if not non_exempt:
        return SubjectResult(
            subject_id=-group_config.group_id,
            marks_obtained=None,
            total_marks=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="EXEMPT" if member_results else "INCOMPLETE",
            kind="SCORED",
            counts_in_total=group_config.counts_in_total,
        )

    total_max = sum((sr.total_marks for sr in non_exempt), Decimal("0"))
    rounded_max = round_decimal(total_max, group_config.decimal_places, group_config.rounding_mode)

    entered = [sr for sr in non_exempt if sr.marks_obtained is not None]
    if not entered:
        return SubjectResult(
            subject_id=-group_config.group_id,
            marks_obtained=None,
            total_marks=rounded_max,
            percentage=None,
            exact_percentage=None,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind="SCORED",
            counts_in_total=group_config.counts_in_total,
        )

    total_obtained = sum(
        (sr.marks_obtained for sr in entered if sr.marks_obtained is not None),
        Decimal("0"),
    )
    rounded_obtained = round_decimal(
        total_obtained, group_config.decimal_places, group_config.rounding_mode
    )

    if total_max > 0:
        exact_pct = (total_obtained * Decimal("100")) / total_max
        display_pct = round_decimal(exact_pct, group_config.decimal_places, group_config.rounding_mode)
    else:
        exact_pct = None
        display_pct = None

    any_incomplete = any(sr.status == "INCOMPLETE" or sr.marks_obtained is None for sr in non_exempt)
    if any_incomplete:
        return SubjectResult(
            subject_id=-group_config.group_id,
            marks_obtained=rounded_obtained,
            total_marks=rounded_max,
            percentage=display_pct,
            exact_percentage=exact_pct,
            grade=None,
            remark=None,
            status="INCOMPLETE",
            kind="SCORED",
            counts_in_total=group_config.counts_in_total,
        )

    if not evaluate_pass_fail:
        # Group-level subject grades are skipped when show_pass_fail = false (Unit Tests).
        grade, remark, band_is_fail = None, None, False
        status: Optional[str] = None
    else:
        grade, remark, band_is_fail = _lookup_scale(
            group_config.grade_scale or overall_scale, exact_pct, total_obtained
        )
        if not group_config.counts_in_pass:
            status = "PASS"
        else:
            failed_threshold = False
            if group_config.pass_marks is not None:
                if total_obtained < group_config.pass_marks:
                    failed_threshold = True
            elif group_config.pass_percentage is not None and exact_pct is not None:
                if exact_pct < group_config.pass_percentage:
                    failed_threshold = True
            status = "FAIL" if (failed_threshold or band_is_fail) else "PASS"

    return SubjectResult(
        subject_id=-group_config.group_id,
        marks_obtained=rounded_obtained,
        total_marks=rounded_max,
        percentage=display_pct,
        exact_percentage=exact_pct,
        grade=grade,
        remark=remark,
        status=status,
        kind="SCORED",
        counts_in_total=group_config.counts_in_total,
    )


def final_result(
    scheme: SchemeConfig,
    exam_overalls: Mapping[int, ExamOverallResult],
) -> ExamOverallResult:
    """Return the overall result for the exam marked ``is_final=True`` in ``scheme``."""
    final_exam = next((e for e in scheme.exams if e.is_final), None)
    if final_exam is None:
        return ExamOverallResult(
            total_obtained=None,
            total_max=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            result_status="INCOMPLETE",
            incomplete_reason="No final exam configured in scheme.",
        )
    ov = exam_overalls.get(final_exam.exam_type_id)
    if ov is None:
        return ExamOverallResult(
            total_obtained=None,
            total_max=Decimal("0"),
            percentage=None,
            exact_percentage=None,
            grade=None,
            result_status="INCOMPLETE",
            incomplete_reason=f"No results computed for final exam '{final_exam.exam_name or final_exam.exam_type_id}'.",
        )
    return ov
