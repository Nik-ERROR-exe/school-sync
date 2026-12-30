"""Database loader for ACTIVE ResultScheme rulebooks.

Loads the ACTIVE ResultScheme for (class_name, academic_year) into plain,
immutable dataclasses for the pure result engine, cached per request (session).
"""
from __future__ import annotations

from weakref import WeakKeyDictionary
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models.result_scheme import (
    GradingScale,
    ResultScheme,
    SchemeExam,
    SchemeSubject,
)

from .engine import (
    ComponentConfig,
    ExamConfig,
    ExamSourceConfig,
    SchemeConfig,
    SubjectConfig,
    SubjectGroupConfig,
)
from .grading import GradeBand, GradingScaleConfig
from .rounding import RoundingMode, to_decimal


MAIN_CODE_ORDER: dict[str, int] = {
    "MAR": 1,
    "HIN": 2,
    "SAN": 3,
    "ENG": 4,
    "MATH": 5,
    "PRAB": 6,
    "ASJ": 7,
    "SCI": 8,
    "S-SCI": 9,
    "MATH1": 10,
    "MATH2": 11,
    "SCI1": 12,
    "SCI2": 13,
    "HIST": 14,
    "GEOG": 15,
}
ACTIVITY_CODE_ORDER: dict[str, int] = {
    "KALAA": 16,
    "DRAW": 17,
    "KARY": 18,
    "SHAR": 19,
}
GRADE_ONLY_CODE_ORDER: dict[str, int] = {
    "WS": 200,
    "RSP": 201,
    "PE": 202,
}


def _norm_exam_name(name: Optional[str]) -> str:
    return " ".join((name or "").strip().lower().split())


_EXPLICIT_UNIT_NAMES = {
    "unit test",
    "unit test 1",
    "unit test 2",
    "unit test i",
    "unit test ii",
    "ut 1",
    "ut 2",
    "ut1",
    "ut2",
}
_EXPLICIT_NON_UNIT_NAMES = {
    "semester 1",
    "semester 2",
    "sem 1",
    "sem 2",
    "sem i",
    "sem ii",
    "semester i",
    "semester ii",
    "annual",
    "final",
    "term 1",
    "term 2",
    "half yearly",
    "prelim",
}


def is_unit_exam_type(name: Optional[str], category: Optional[str] = None) -> bool:
    """Detect Unit Test exams primarily by normalized name, falling back to category='UNIT'."""
    norm = _norm_exam_name(name)
    if norm in _EXPLICIT_UNIT_NAMES or "unit test" in norm or norm.startswith("ut "):
        return True
    if norm in _EXPLICIT_NON_UNIT_NAMES or "semester" in norm:
        return False
    return (category or "").strip().upper() == "UNIT"


def subject_code_sort_key(
    code: Optional[str], subject_id: int, kind: Optional[str] = None
) -> tuple[int, int]:
    """Canonical subject ordering: main -> grouped member mains -> activity -> rest -> grade-only."""
    cu = (code or "").strip().upper()
    if cu in GRADE_ONLY_CODE_ORDER:
        rank = GRADE_ONLY_CODE_ORDER[cu]
    elif (kind or "").upper() == "GRADE_ONLY":
        rank = 250
    elif cu in MAIN_CODE_ORDER:
        rank = MAIN_CODE_ORDER[cu]
    elif cu in ACTIVITY_CODE_ORDER:
        rank = ACTIVITY_CODE_ORDER[cu]
    else:
        rank = 100
    return (rank, subject_id)


def sort_scheme_subjects_read_time(subjects: list[SchemeSubject]) -> list[SchemeSubject]:
    """Sort SchemeSubject rows by explicit display_order (grade-only last), or canonical order if 0/all-equal."""
    if not subjects:
        return []
    distinct_orders = {ss.display_order for ss in subjects}
    if len(distinct_orders) <= 1 or all(ss.display_order == 0 for ss in subjects):
        ordered = sorted(
            subjects,
            key=lambda ss: subject_code_sort_key(
                ss.subject.code if ss.subject else None, ss.subject_id, ss.kind
            ),
        )
    else:
        ordered = sorted(
            subjects,
            key=lambda ss: (
                1 if ss.kind == "GRADE_ONLY" else 0,
                ss.display_order if ss.display_order > 0 else 999999,
                subject_code_sort_key(
                    ss.subject.code if ss.subject else None, ss.subject_id, ss.kind
                ),
            ),
        )

    # Keep members of any subject group contiguous at the position of its first member
    first_pos_by_group: dict[int, int] = {}
    for idx, ss in enumerate(ordered):
        if ss.group_id is not None and ss.group_id not in first_pos_by_group:
            first_pos_by_group[ss.group_id] = idx

    if not first_pos_by_group:
        return ordered

    return sorted(
        ordered,
        key=lambda ss: (
            first_pos_by_group[ss.group_id] if ss.group_id is not None else ordered.index(ss),
            ordered.index(ss),
        ),
    )


# Process-level cache keyed by SQLAlchemy Engine/sync_engine so isolated test DBs
# never collide, invalidated whenever a scheme is activated or modified.
_ACTIVE_SCHEME_CACHE: WeakKeyDictionary[Any, dict[tuple[str, str], Optional[SchemeConfig]]] = (
    WeakKeyDictionary()
)


def invalidate_active_scheme_cache(db: Optional[AsyncSession] = None) -> None:
    if db is not None:
        db.info.pop("_result_scheme_cache", None)
        bind = db.get_bind()
        if bind is not None:
            _ACTIVE_SCHEME_CACHE.pop(bind, None)
            return
    _ACTIVE_SCHEME_CACHE.clear()


def _get_engine_cache(db: AsyncSession) -> Optional[dict[tuple[str, str], Optional[SchemeConfig]]]:
    bind = db.get_bind()
    if bind is None:
        return None
    cache = _ACTIVE_SCHEME_CACHE.get(bind)
    if cache is None:
        cache = {}
        _ACTIVE_SCHEME_CACHE[bind] = cache
    return cache


def _to_scale_config(scale: Optional[GradingScale]) -> Optional[GradingScaleConfig]:
    if scale is None:
        return None
    bands = tuple(
        GradeBand(
            grade=b.grade,
            min_value=to_decimal(b.min_value),
            remark=b.remark,
            grade_point=to_decimal(b.grade_point) if b.grade_point is not None else None,
            is_fail=bool(b.is_fail),
            sort_order=b.sort_order,
        )
        for b in sorted(scale.bands, key=lambda x: x.sort_order)
    )
    return GradingScaleConfig(
        id=scale.id,
        name=scale.name,
        basis=scale.basis,
        bands=bands,
    )


def _to_scheme_config(scheme: ResultScheme) -> SchemeConfig:
    overall_scale = _to_scale_config(scheme.overall_scale)
    rounding_mode = RoundingMode(scheme.rounding_mode)

    ordered_subjects = sort_scheme_subjects_read_time(list(scheme.subjects))
    subject_configs: list[SubjectConfig] = []
    pos_by_subj_id: dict[int, int] = {}
    for idx, ss in enumerate(ordered_subjects, start=1):
        subj_scale = _to_scale_config(ss.grade_scale) or overall_scale
        eff_order = ss.display_order if len({s.display_order for s in scheme.subjects}) > 1 and ss.display_order > 0 else idx
        pos_by_subj_id[ss.subject_id] = idx
        subject_configs.append(
            SubjectConfig(
                subject_id=ss.subject_id,
                subject_name=ss.subject.subject_name if ss.subject else "",
                kind=ss.kind,
                slot_code=ss.slot_code,
                counts_in_total=bool(ss.counts_in_total),
                max_marks=ss.max_marks,
                pass_percentage=ss.pass_percent if ss.pass_percent is not None else scheme.pass_percent,
                pass_marks=ss.pass_marks,
                counts_in_pass=bool(ss.counts_in_pass),
                show_grade=bool(getattr(ss, "show_grade", True)),
                grade_scale=subj_scale,
                rounding_mode=rounding_mode,
                decimal_places=scheme.percent_decimals,
                absent_fails_subject=(ss.group_id is None),
                group_id=ss.group_id,
                display_order=eff_order,
            )
        )

    members_by_group_id: dict[int, list[int]] = {}
    for ss in ordered_subjects:
        if ss.group_id is not None:
            members_by_group_id.setdefault(ss.group_id, []).append(ss.subject_id)

    group_configs: list[SubjectGroupConfig] = []
    for sg in getattr(scheme, "subject_groups", []) or []:
        member_ids = tuple(members_by_group_id.get(sg.id, []))
        first_member_order = (
            min(pos_by_subj_id[mid] for mid in member_ids)
            if member_ids
            else (sg.display_order or 999999)
        )
        group_configs.append(
            SubjectGroupConfig(
                group_id=sg.id,
                code=sg.code,
                name_en=sg.name_en,
                name_mr=sg.name_mr,
                counts_in_total=bool(sg.counts_in_total),
                counts_in_pass=bool(sg.counts_in_pass),
                pass_percentage=sg.pass_percent if sg.pass_percent is not None else scheme.pass_percent,
                pass_marks=sg.pass_marks,
                display_order=first_member_order,
                member_subject_ids=member_ids,
                grade_scale=overall_scale,
                rounding_mode=rounding_mode,
                decimal_places=scheme.percent_decimals,
            )
        )
    group_configs.sort(key=lambda g: (g.display_order, g.group_id))

    exam_by_id = {e.id: e for e in scheme.exams}
    exam_configs: list[ExamConfig] = []
    for se in sorted(scheme.exams, key=lambda x: (x.display_order, x.id)):
        comps_by_subj: dict[int, list[ComponentConfig]] = {}
        for sc in sorted(se.components, key=lambda x: (x.display_order, x.id)):
            comps_by_subj.setdefault(sc.subject_id, []).append(
                ComponentConfig(
                    component_code=sc.code,
                    max_marks=sc.max_marks,
                    display_label=sc.display_label,
                    display_order=sc.display_order,
                    counted_max=sc.counted_max,
                    pass_min=sc.pass_min,
                    include_in_total=bool(sc.include_in_total),
                    include_in_pass=bool(sc.include_in_pass),
                    is_required=bool(sc.is_required),
                )
            )

        sources = tuple(
            ExamSourceConfig(
                source_exam_id=src.source_exam_id,
                source_exam_type_id=(
                    exam_by_id[src.source_exam_id].exam_type_id
                    if src.source_exam_id in exam_by_id
                    else 0
                ),
                weight=src.weight,
            )
            for src in se.sources
        )

        exam_configs.append(
            ExamConfig(
                scheme_exam_id=se.id,
                exam_type_id=se.exam_type_id,
                exam_name=se.exam_type.name if se.exam_type else "",
                kind=se.kind,
                display_order=se.display_order,
                method=se.method,
                normalize_to=se.normalize_to,
                best_of_n=se.best_of_n,
                subject_round_decimals=se.subject_round_decimals,
                subject_round_mode=(
                    RoundingMode(se.subject_round_mode)
                    if se.subject_round_mode
                    else None
                ),
                is_final=bool(se.is_final),
                show_pass_fail=bool(getattr(se, "show_pass_fail", True)),
                component_filter=(
                    tuple(p.strip() for p in se.component_filter.split(",") if p.strip())
                    if se.component_filter
                    else None
                ),
                subject_filter=(
                    tuple(int(p.strip()) for p in se.subject_filter.split(",") if p.strip())
                    if se.subject_filter
                    else None
                ),
                grade_scale=_to_scale_config(se.grade_scale),
                pass_marks=se.pass_marks,
                sources=sources,
                components_by_subject={k: tuple(v) for k, v in comps_by_subj.items()},
            )
        )

    return SchemeConfig(
        id=scheme.id,
        class_name=scheme.class_name,
        academic_year=scheme.academic_year,
        version=scheme.version,
        name=scheme.name,
        status=scheme.status,
        overall_scale=overall_scale,
        pass_percent=scheme.pass_percent,
        percent_decimals=scheme.percent_decimals,
        rounding_mode=rounding_mode,
        rank_scope=scheme.rank_scope,
        rank_basis=scheme.rank_basis,
        rank_include_failed=bool(scheme.rank_include_failed),
        missing_source_policy=scheme.missing_source_policy,
        exams=tuple(exam_configs),
        subjects=tuple(subject_configs),
        subject_groups=tuple(group_configs),
    )


async def load_active_scheme(
    db: AsyncSession,
    class_name: str,
    academic_year: str,
    cache: Optional[dict[tuple[str, str], Optional[SchemeConfig]]] = None,
) -> Optional[SchemeConfig]:
    """Load the ACTIVE ResultScheme for (class_name, academic_year).

    Results are cached per request (either in ``cache`` or ``db.info``).
    """
    req_cache = (
        cache
        if cache is not None
        else db.info.setdefault("_result_scheme_cache", {})
    )
    key = (class_name, academic_year)
    if key in req_cache:
        return req_cache[key]

    eng_cache = _get_engine_cache(db) if cache is None else None
    if eng_cache is not None and key in eng_cache:
        req_cache[key] = eng_cache[key]
        return eng_cache[key]

    stmt = (
        select(ResultScheme)
        .options(
            joinedload(ResultScheme.overall_scale).selectinload(GradingScale.bands),
            selectinload(ResultScheme.subjects).joinedload(SchemeSubject.subject),
            selectinload(ResultScheme.subjects)
            .joinedload(SchemeSubject.grade_scale)
            .selectinload(GradingScale.bands),
            selectinload(ResultScheme.subject_groups),
            selectinload(ResultScheme.exams).joinedload(SchemeExam.exam_type),
            selectinload(ResultScheme.exams)
            .joinedload(SchemeExam.grade_scale)
            .selectinload(GradingScale.bands),
            selectinload(ResultScheme.exams).selectinload(SchemeExam.sources),
            selectinload(ResultScheme.exams).selectinload(SchemeExam.components),
        )
        .where(
            ResultScheme.class_name == class_name,
            ResultScheme.academic_year == academic_year,
            ResultScheme.status == "ACTIVE",
        )
    )
    scheme = (await db.scalars(stmt)).first()
    config = _to_scheme_config(scheme) if scheme is not None else None
    req_cache[key] = config
    if eng_cache is not None and config is not None:
        eng_cache[key] = config
    return config
