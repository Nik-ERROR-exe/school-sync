"""Database loader for ACTIVE ResultScheme rulebooks.

Loads the ACTIVE ResultScheme for (class_name, academic_year) into plain,
immutable dataclasses for the pure result engine, cached per request (session).
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
)
from .grading import GradeBand, GradingScaleConfig
from .rounding import RoundingMode, to_decimal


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

    subject_configs: list[SubjectConfig] = []
    for ss in sorted(scheme.subjects, key=lambda x: (x.display_order, x.id)):
        subj_scale = _to_scale_config(ss.grade_scale) or overall_scale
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
                grade_scale=subj_scale,
                rounding_mode=rounding_mode,
                decimal_places=scheme.percent_decimals,
                display_order=ss.display_order,
            )
        )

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

    stmt = (
        select(ResultScheme)
        .options(
            selectinload(ResultScheme.overall_scale).selectinload(GradingScale.bands),
            selectinload(ResultScheme.subjects).selectinload(SchemeSubject.subject),
            selectinload(ResultScheme.subjects)
            .selectinload(SchemeSubject.grade_scale)
            .selectinload(GradingScale.bands),
            selectinload(ResultScheme.exams).selectinload(SchemeExam.exam_type),
            selectinload(ResultScheme.exams)
            .selectinload(SchemeExam.grade_scale)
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
    return config
