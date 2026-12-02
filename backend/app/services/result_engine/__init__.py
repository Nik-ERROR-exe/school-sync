"""Pure result calculation engine (Decimal-only, no DB access)."""
from .engine import (
    ComponentConfig,
    ExamOverallConfig,
    ExamOverallResult,
    RankConfig,
    StudentOverallEntry,
    SubjectConfig,
    SubjectResult,
    compute_exam_overall,
    compute_rank,
    compute_subject,
)
from .grading import DEFAULT_GRADE_BANDS, GradeBand, lookup_grade
from .rounding import RoundingMode, round_decimal, to_decimal

__all__ = [
    "ComponentConfig",
    "DEFAULT_GRADE_BANDS",
    "ExamOverallConfig",
    "ExamOverallResult",
    "GradeBand",
    "RankConfig",
    "RoundingMode",
    "StudentOverallEntry",
    "SubjectConfig",
    "SubjectResult",
    "compute_exam_overall",
    "compute_rank",
    "compute_subject",
    "lookup_grade",
    "round_decimal",
    "to_decimal",
]
