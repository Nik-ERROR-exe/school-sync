from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.date_utils import get_current_academic_year
from app.database import get_db
from app.models.result_scheme import (
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeExamSource,
    SchemeSubject,
)
from app.models.school_class import SchoolClass, class_subjects
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.schemas.result_scheme import (
    BulkAddComponentRequest,
    CopyExamComponentsRequest,
    ResultSchemeCreate,
    ResultSchemeDetailResponse,
    ResultSchemeSummaryResponse,
    ResultSchemeUpdate,
    SchemeComponentsReplaceRequest,
    SchemeCopyRequest,
    SchemeExamsReplaceRequest,
    SchemeSubjectsReplaceRequest,
    SchemeValidationResponse,
    TestCalculateRequest,
)
from app.services.result_engine import (
    ComponentMarkInput,
    ExamOverallConfig,
    SubjectConfig,
    SubjectResult,
    compute_derived_subject,
    compute_exam_overall,
    compute_subject,
)
from app.services.result_engine.scheme_loader import _to_scheme_config
from app.services.result_service import compute_class_exam_results

router = APIRouter(
    prefix="/admin/result-schemes",
    tags=["Admin - Result Schemes"],
    dependencies=[Depends(require_admin)],
)

# Tracks scheme IDs exercised via test-calculate in this process for validation warnings.
_TESTED_SCHEME_IDS: set[int] = set()


async def _load_scheme_detail(db: AsyncSession, scheme_id: int) -> ResultScheme:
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
        .where(ResultScheme.id == scheme_id)
        .execution_options(populate_existing=True)
    )
    scheme = (await db.scalars(stmt)).first()
    if scheme is None:
        raise HTTPException(status_code=404, detail="Result scheme not found")
    return scheme


def _ensure_draft(scheme: ResultScheme) -> None:
    if scheme.status != "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot modify a {scheme.status} scheme. Create a new DRAFT copy instead.",
        )


def _detail_to_response(scheme: ResultScheme) -> ResultSchemeDetailResponse:
    exam_type_by_id = {e.id: e.exam_type_id for e in scheme.exams}
    exams_out = []
    for se in sorted(scheme.exams, key=lambda x: (x.display_order, x.id)):
        sources_out = [
            {
                "id": src.id,
                "derived_exam_id": src.derived_exam_id,
                "source_exam_id": src.source_exam_id,
                "source_exam_type_id": exam_type_by_id.get(src.source_exam_id),
                "weight": src.weight,
            }
            for src in se.sources
        ]
        exams_out.append(
            {
                "id": se.id,
                "scheme_id": se.scheme_id,
                "exam_type_id": se.exam_type_id,
                "kind": se.kind,
                "display_order": se.display_order,
                "method": se.method,
                "normalize_to": se.normalize_to,
                "best_of_n": se.best_of_n,
                "subject_round_decimals": se.subject_round_decimals,
                "subject_round_mode": se.subject_round_mode,
                "is_final": se.is_final,
                "component_filter": se.component_filter,
                "subject_filter": se.subject_filter,
                "grade_scale_id": se.grade_scale_id,
                "pass_marks": se.pass_marks,
                "sources": sources_out,
                "components": sorted(
                    se.components, key=lambda c: (c.display_order, c.id)
                ),
            }
        )

    return ResultSchemeDetailResponse(
        id=scheme.id,
        class_name=scheme.class_name,
        academic_year=scheme.academic_year,
        version=scheme.version,
        name=scheme.name,
        status=scheme.status,
        overall_scale_id=scheme.overall_scale_id,
        pass_percent=scheme.pass_percent,
        percent_decimals=scheme.percent_decimals,
        rounding_mode=scheme.rounding_mode,
        rank_scope=scheme.rank_scope,
        rank_basis=scheme.rank_basis,
        rank_include_failed=scheme.rank_include_failed,
        missing_source_policy=scheme.missing_source_policy,
        change_note=scheme.change_note,
        created_by=scheme.created_by,
        created_at=scheme.created_at,
        activated_at=scheme.activated_at,
        overall_scale=scheme.overall_scale,
        exams=exams_out,
        subjects=sorted(scheme.subjects, key=lambda s: (s.display_order, s.id)),
    )


async def _next_version(db: AsyncSession, class_name: str, academic_year: str) -> int:
    max_ver = (
        await db.scalar(
            select(func.max(ResultScheme.version)).where(
                ResultScheme.class_name == class_name,
                ResultScheme.academic_year == academic_year,
            )
        )
    ) or 0
    return int(max_ver) + 1


@router.get("/", response_model=List[ResultSchemeSummaryResponse])
async def list_result_schemes(
    class_name: Optional[str] = Query(None),
    academic_year: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ResultScheme)
    if class_name:
        stmt = stmt.where(ResultScheme.class_name == class_name)
    if academic_year:
        stmt = stmt.where(ResultScheme.academic_year == academic_year)
    if status_filter:
        stmt = stmt.where(ResultScheme.status == status_filter)
    stmt = stmt.order_by(
        ResultScheme.class_name,
        ResultScheme.academic_year.desc(),
        ResultScheme.version.desc(),
    )
    return list((await db.scalars(stmt)).all())


@router.post("/", response_model=ResultSchemeDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_result_scheme(
    data: ResultSchemeCreate,
    admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    acad_year = data.academic_year or get_current_academic_year()
    version = await _next_version(db, data.class_name, acad_year)
    scheme = ResultScheme(
        class_name=data.class_name,
        academic_year=acad_year,
        version=version,
        name=data.name or f"Std {data.class_name} ({acad_year}) v{version}",
        status="DRAFT",
        overall_scale_id=data.overall_scale_id,
        pass_percent=data.pass_percent,
        percent_decimals=data.percent_decimals,
        rounding_mode=data.rounding_mode,
        rank_scope=data.rank_scope,
        rank_basis=data.rank_basis,
        rank_include_failed=data.rank_include_failed,
        missing_source_policy=data.missing_source_policy,
        change_note=data.change_note,
        created_by=admin.id,
    )
    db.add(scheme)
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.get("/{scheme_id}", response_model=ResultSchemeDetailResponse)
async def get_result_scheme(scheme_id: int, db: AsyncSession = Depends(get_db)):
    return _detail_to_response(await _load_scheme_detail(db, scheme_id))


@router.put("/{scheme_id}", response_model=ResultSchemeDetailResponse)
async def update_result_scheme(
    scheme_id: int,
    data: ResultSchemeUpdate,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)
    for field, val in data.model_dump(exclude_unset=True).items():
        setattr(scheme, field, val)
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.post("/{scheme_id}/copy", response_model=ResultSchemeDetailResponse, status_code=status.HTTP_201_CREATED)
async def copy_result_scheme(
    scheme_id: int,
    data: Optional[SchemeCopyRequest] = None,
    admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    src = await _load_scheme_detail(db, scheme_id)
    req = data or SchemeCopyRequest()
    target_class = req.target_class_name or src.class_name
    target_year = req.target_academic_year or src.academic_year
    version = await _next_version(db, target_class, target_year)

    new_scheme = ResultScheme(
        class_name=target_class,
        academic_year=target_year,
        version=version,
        name=req.name or f"Std {target_class} ({target_year}) v{version}",
        status="DRAFT",
        overall_scale_id=src.overall_scale_id,
        pass_percent=src.pass_percent,
        percent_decimals=src.percent_decimals,
        rounding_mode=src.rounding_mode,
        rank_scope=src.rank_scope,
        rank_basis=src.rank_basis,
        rank_include_failed=src.rank_include_failed,
        missing_source_policy=src.missing_source_policy,
        change_note=req.change_note,
        created_by=admin.id,
    )
    db.add(new_scheme)
    await db.flush()

    for ss in src.subjects:
        db.add(
            SchemeSubject(
                scheme_id=new_scheme.id,
                subject_id=ss.subject_id,
                kind=ss.kind,
                slot_code=ss.slot_code,
                counts_in_total=ss.counts_in_total,
                max_marks=ss.max_marks,
                pass_percent=ss.pass_percent,
                pass_marks=ss.pass_marks,
                counts_in_pass=ss.counts_in_pass,
                grade_scale_id=ss.grade_scale_id,
                display_order=ss.display_order,
            )
        )

    exam_id_map: dict[int, int] = {}
    for se in src.exams:
        new_se = SchemeExam(
            scheme_id=new_scheme.id,
            exam_type_id=se.exam_type_id,
            kind=se.kind,
            display_order=se.display_order,
            method=se.method,
            normalize_to=se.normalize_to,
            best_of_n=se.best_of_n,
            subject_round_decimals=se.subject_round_decimals,
            subject_round_mode=se.subject_round_mode,
            is_final=se.is_final,
            component_filter=se.component_filter,
            subject_filter=se.subject_filter,
            grade_scale_id=se.grade_scale_id,
            pass_marks=se.pass_marks,
        )
        db.add(new_se)
        await db.flush()
        exam_id_map[se.id] = new_se.id

        for sc in se.components:
            db.add(
                SchemeComponent(
                    scheme_exam_id=new_se.id,
                    subject_id=sc.subject_id,
                    code=sc.code,
                    display_label=sc.display_label,
                    max_marks=sc.max_marks,
                    counted_max=sc.counted_max,
                    pass_min=sc.pass_min,
                    include_in_total=sc.include_in_total,
                    include_in_pass=sc.include_in_pass,
                    is_required=sc.is_required,
                    display_order=sc.display_order,
                )
            )

    for se in src.exams:
        for s_src in se.sources:
            if s_src.source_exam_id in exam_id_map:
                db.add(
                    SchemeExamSource(
                        derived_exam_id=exam_id_map[se.id],
                        source_exam_id=exam_id_map[s_src.source_exam_id],
                        weight=s_src.weight,
                    )
                )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, new_scheme.id))


@router.put("/{scheme_id}/exams", response_model=ResultSchemeDetailResponse)
async def replace_scheme_exams(
    scheme_id: int,
    data: SchemeExamsReplaceRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    scheme.exams.clear()
    await db.flush()

    by_exam_type: dict[int, SchemeExam] = {}
    for ex in data.exams:
        se = SchemeExam(
            scheme_id=scheme.id,
            exam_type_id=ex.exam_type_id,
            kind=ex.kind,
            display_order=ex.display_order,
            method=ex.method,
            normalize_to=ex.normalize_to,
            best_of_n=ex.best_of_n,
            subject_round_decimals=ex.subject_round_decimals,
            subject_round_mode=ex.subject_round_mode,
            is_final=ex.is_final,
            component_filter=ex.component_filter,
            subject_filter=ex.subject_filter,
            grade_scale_id=ex.grade_scale_id,
            pass_marks=ex.pass_marks,
        )
        db.add(se)
        await db.flush()
        by_exam_type[ex.exam_type_id] = se

    for ex in data.exams:
        derived_se = by_exam_type[ex.exam_type_id]
        for src in ex.sources:
            if src.source_exam_type_id not in by_exam_type:
                raise HTTPException(
                    status_code=400,
                    detail=f"Source exam_type_id {src.source_exam_type_id} is not in this scheme",
                )
            db.add(
                SchemeExamSource(
                    derived_exam_id=derived_se.id,
                    source_exam_id=by_exam_type[src.source_exam_type_id].id,
                    weight=src.weight,
                )
            )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.put("/{scheme_id}/subjects", response_model=ResultSchemeDetailResponse)
async def replace_scheme_subjects(
    scheme_id: int,
    data: SchemeSubjectsReplaceRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    scheme.subjects.clear()
    await db.flush()

    for s in data.subjects:
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.subject_id,
                kind=s.kind,
                slot_code=s.slot_code,
                counts_in_total=s.counts_in_total,
                max_marks=s.max_marks,
                pass_percent=s.pass_percent,
                pass_marks=s.pass_marks,
                counts_in_pass=s.counts_in_pass,
                grade_scale_id=s.grade_scale_id,
                display_order=s.display_order,
            )
        )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.put("/{scheme_id}/components", response_model=ResultSchemeDetailResponse)
async def replace_scheme_components(
    scheme_id: int,
    data: SchemeComponentsReplaceRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    exam_by_type = {e.exam_type_id: e for e in scheme.exams}
    for se in scheme.exams:
        se.components.clear()
    await db.flush()

    for c in data.components:
        se = exam_by_type.get(c.exam_type_id)
        if se is None:
            raise HTTPException(
                status_code=400,
                detail=f"exam_type_id {c.exam_type_id} is not configured in this scheme",
            )
        db.add(
            SchemeComponent(
                scheme_exam_id=se.id,
                subject_id=c.subject_id,
                code=c.code,
                display_label=c.display_label,
                max_marks=c.max_marks,
                counted_max=c.counted_max,
                pass_min=c.pass_min,
                include_in_total=c.include_in_total,
                include_in_pass=c.include_in_pass,
                is_required=c.is_required,
                display_order=c.display_order,
            )
        )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.post("/{scheme_id}/components/copy-exam", response_model=ResultSchemeDetailResponse)
async def copy_exam_components(
    scheme_id: int,
    data: CopyExamComponentsRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    exam_by_type = {e.exam_type_id: e for e in scheme.exams}
    src_exam = exam_by_type.get(data.source_exam_type_id)
    tgt_exam = exam_by_type.get(data.target_exam_type_id)
    if src_exam is None or tgt_exam is None:
        raise HTTPException(
            status_code=404,
            detail="Source or target exam_type_id not found in this scheme",
        )

    existing_keys = {(c.subject_id, c.code) for c in tgt_exam.components}
    for c in src_exam.components:
        if (c.subject_id, c.code) in existing_keys:
            continue
        db.add(
            SchemeComponent(
                scheme_exam_id=tgt_exam.id,
                subject_id=c.subject_id,
                code=c.code,
                display_label=c.display_label,
                max_marks=c.max_marks,
                counted_max=c.counted_max,
                pass_min=c.pass_min,
                include_in_total=c.include_in_total,
                include_in_pass=c.include_in_pass,
                is_required=c.is_required,
                display_order=c.display_order,
            )
        )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.post("/{scheme_id}/components/bulk", response_model=ResultSchemeDetailResponse)
async def bulk_add_component(
    scheme_id: int,
    data: BulkAddComponentRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    exam_by_type = {e.exam_type_id: e for e in scheme.exams}
    for ex_type_id in data.exam_type_ids:
        se = exam_by_type.get(ex_type_id)
        if se is None:
            raise HTTPException(
                status_code=404,
                detail=f"exam_type_id {ex_type_id} not found in this scheme",
            )
        existing_keys = {(c.subject_id, c.code) for c in se.components}
        for subj_id in data.subject_ids:
            if (subj_id, data.code) in existing_keys:
                continue
            db.add(
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=subj_id,
                    code=data.code,
                    display_label=data.display_label,
                    max_marks=data.max_marks,
                    counted_max=data.counted_max,
                    pass_min=data.pass_min,
                    include_in_total=data.include_in_total,
                    include_in_pass=data.include_in_pass,
                    is_required=data.is_required,
                    display_order=data.display_order,
                )
            )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


async def _compute_subject_coverage(
    db: AsyncSession, scheme: ResultScheme
) -> tuple[list[dict], list[str]]:
    classes = list(
        (
            await db.scalars(
                select(SchoolClass)
                .where(SchoolClass.class_name == scheme.class_name)
                .order_by(SchoolClass.division)
            )
        ).all()
    )
    class_ids = [c.id for c in classes]
    div_by_class_id = {c.id: c.division for c in classes}

    subj_divs: dict[int, list[str]] = {}
    if class_ids:
        rows = (
            await db.execute(
                select(class_subjects.c.subject_id, class_subjects.c.class_id).where(
                    class_subjects.c.class_id.in_(class_ids)
                )
            )
        ).all()
        for sid, cid in rows:
            div = div_by_class_id.get(cid)
            if div and div not in subj_divs.setdefault(sid, []):
                subj_divs[sid].append(div)

    coverage = []
    warnings = []
    for ss in sorted(scheme.subjects, key=lambda x: (x.display_order, x.id)):
        divs = sorted(subj_divs.get(ss.subject_id, []))
        sname = ss.subject.subject_name if ss.subject else f"Subject {ss.subject_id}"
        coverage.append(
            {
                "subject_id": ss.subject_id,
                "subject_name": sname,
                "divisions": divs,
            }
        )
        if not divs:
            warnings.append(
                f"Subject '{sname}' is in the scheme but assigned to no division of standard '{scheme.class_name}'."
            )
    return coverage, warnings


@router.get("/{scheme_id}/subject-coverage")
async def get_subject_coverage(scheme_id: int, db: AsyncSession = Depends(get_db)):
    scheme = await _load_scheme_detail(db, scheme_id)
    coverage, warnings = await _compute_subject_coverage(db, scheme)
    return {"class_name": scheme.class_name, "subjects": coverage, "warnings": warnings}


def _validate_grade_scale(scale: Optional[GradingScale], label: str, errors: list[str]) -> None:
    if scale is None:
        return
    if not scale.bands:
        errors.append(f"Grading scale '{label}' has no grade bands.")
        return
    mins = [b.min_value for b in scale.bands]
    if len(mins) != len(set(mins)):
        errors.append(f"Grading scale '{label}' has duplicate minimum values.")
    if min(mins) > Decimal("0"):
        errors.append(
            f"Grading scale '{label}' has a gap below {min(mins)} (must include 0)."
        )


async def _run_scheme_validation(
    db: AsyncSession, scheme: ResultScheme
) -> SchemeValidationResponse:
    errors: list[str] = []
    warnings: list[str] = []

    if scheme.overall_scale is not None:
        _validate_grade_scale(scheme.overall_scale, scheme.overall_scale.name, errors)
    for ss in scheme.subjects:
        if ss.grade_scale is not None:
            _validate_grade_scale(ss.grade_scale, ss.grade_scale.name, errors)

    exam_ids = {e.id for e in scheme.exams}
    exam_by_id = {e.id: e for e in scheme.exams}
    direct_exams = [e for e in scheme.exams if e.kind == "DIRECT"]
    derived_exams = [e for e in scheme.exams if e.kind == "DERIVED"]
    subj_by_id = {ss.subject_id: ss for ss in scheme.subjects}

    for de in derived_exams:
        if not de.sources:
            errors.append(f"Derived exam {de.exam_type_id} has no source exams.")
            continue
        for src in de.sources:
            if src.source_exam_id not in exam_ids:
                errors.append(
                    f"Derived exam {de.exam_type_id} references missing source exam {src.source_exam_id}."
                )
        if de.method == "WEIGHTED_PERCENT":
            total_w = sum((s.weight or Decimal("0") for s in de.sources), Decimal("0"))
            if total_w != Decimal("100"):
                errors.append(
                    f"Derived exam {de.exam_type_id} weights sum to {total_w}, must equal 100."
                )
        if de.method == "COMPONENT_SUBSET":
            if len(de.sources) != 1:
                errors.append(
                    f"COMPONENT_SUBSET exam {de.exam_type_id} must have exactly one source exam."
                )
            else:
                src_exam = exam_by_id.get(de.sources[0].source_exam_id)
                if src_exam is not None and de.component_filter:
                    src_codes = {c.code for c in src_exam.components}
                    for code in [p.strip() for p in de.component_filter.split(",") if p.strip()]:
                        if code not in src_codes:
                            errors.append(
                                f"COMPONENT_SUBSET exam {de.exam_type_id} filter code '{code}' not found in source exam."
                            )
            if de.subject_filter:
                for raw_sid in [p.strip() for p in de.subject_filter.split(",") if p.strip()]:
                    if not raw_sid.isdigit() or int(raw_sid) not in subj_by_id:
                        errors.append(
                            f"COMPONENT_SUBSET exam {de.exam_type_id} subject_filter '{raw_sid}' is not in the rulebook."
                        )
            if de.pass_marks is not None and de.pass_marks <= Decimal("0"):
                errors.append(
                    f"COMPONENT_SUBSET exam {de.exam_type_id} pass_marks must be greater than 0."
                )
    for ss in scheme.subjects:
        sname = ss.subject.subject_name if ss.subject else f"Subject {ss.subject_id}"
        if ss.kind == "SCORED":
            has_parts = any(
                any(c.subject_id == ss.subject_id for c in de.components)
                for de in direct_exams
            )
            if direct_exams and not has_parts:
                errors.append(f"Scored subject '{sname}' has no parts configured in any direct exam.")

    for de in direct_exams:
        totals_by_subj: dict[int, Decimal] = {}
        for c in de.components:
            if c.include_in_total:
                totals_by_subj[c.subject_id] = totals_by_subj.get(c.subject_id, Decimal("0")) + c.max_marks
        for sid, comp_sum in totals_by_subj.items():
            ss = subj_by_id.get(sid)
            sname = ss.subject.subject_name if ss and ss.subject else f"Subject {sid}"
            if ss and ss.max_marks is not None and comp_sum > ss.max_marks:
                errors.append(
                    f"Subject '{sname}' part max total ({comp_sum}) exceeds subject max ({ss.max_marks})."
                )
            if comp_sum > 0 and comp_sum % Decimal("5") != 0:
                warnings.append(
                    f"Subject '{sname}' has an unusual total ({comp_sum}) in exam {de.exam_type_id}."
                )

    _, cov_warnings = await _compute_subject_coverage(db, scheme)
    warnings.extend(cov_warnings)

    if scheme.id not in _TESTED_SCHEME_IDS:
        warnings.append("Test calculator has not been run for this scheme yet.")

    return SchemeValidationResponse(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
    )


@router.post("/{scheme_id}/validate", response_model=SchemeValidationResponse)
async def validate_result_scheme(scheme_id: int, db: AsyncSession = Depends(get_db)):
    scheme = await _load_scheme_detail(db, scheme_id)
    return await _run_scheme_validation(db, scheme)


@router.post("/{scheme_id}/activate", response_model=ResultSchemeDetailResponse)
async def activate_result_scheme(scheme_id: int, db: AsyncSession = Depends(get_db)):
    scheme = await _load_scheme_detail(db, scheme_id)
    if scheme.status == "ACTIVE":
        return _detail_to_response(scheme)

    validation = await _run_scheme_validation(db, scheme)
    if not validation.valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Cannot activate scheme with validation errors.",
                "errors": validation.errors,
                "warnings": validation.warnings,
            },
        )

    prev_active = list(
        (
            await db.scalars(
                select(ResultScheme).where(
                    ResultScheme.class_name == scheme.class_name,
                    ResultScheme.academic_year == scheme.academic_year,
                    ResultScheme.status == "ACTIVE",
                    ResultScheme.id != scheme.id,
                )
            )
        ).all()
    )
    for old in prev_active:
        old.status = "ARCHIVED"

    scheme.status = "ACTIVE"
    scheme.activated_at = datetime.utcnow()
    await db.commit()
    db.info.pop("_result_scheme_cache", None)
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.post("/{scheme_id}/test-calculate")
async def test_calculate_scheme(
    scheme_id: int,
    data: TestCalculateRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    cfg = _to_scheme_config(scheme)
    _TESTED_SCHEME_IDS.add(scheme.id)

    exam_by_type = {e.exam_type_id: e for e in cfg.exams}
    exam_by_id = {e.scheme_exam_id: e for e in cfg.exams}
    target_exam = exam_by_type.get(data.exam_type_id)
    if target_exam is None:
        raise HTTPException(status_code=404, detail="exam_type_id not found in scheme")

    def _subj_cfg_for_exam(ss: SubjectConfig, ex_cfg) -> SubjectConfig:
        comps = ex_cfg.components_by_subject.get(ss.subject_id, ())
        return SubjectConfig(
            subject_id=ss.subject_id,
            subject_name=ss.subject_name,
            components=comps,
            kind=ss.kind,
            slot_code=ss.slot_code,
            counts_in_total=ss.counts_in_total,
            max_marks=ss.max_marks,
            pass_percentage=ss.pass_percentage,
            grade_scale=ss.grade_scale,
            rounding_mode=ss.rounding_mode,
            decimal_places=ss.decimal_places,
            display_order=ss.display_order,
        )

    subj_results: list[SubjectResult] = []
    for ss in cfg.subjects:
        if target_exam.kind == "DERIVED":
            source_srs = []
            for src in target_exam.sources:
                src_ex = exam_by_id.get(src.source_exam_id)
                if src_ex is None:
                    source_srs.append((src, None))
                    continue
                s_cfg = _subj_cfg_for_exam(ss, src_ex)
                ex_marks = data.marks.get(src_ex.exam_type_id, {}).get(ss.subject_id, {})
                parts = {
                    code: ComponentMarkInput(p.marks_obtained, p.mark_status)
                    for code, p in ex_marks.items()
                }
                sr_src = compute_subject(parts, s_cfg) if s_cfg.components else None
                source_srs.append((src, sr_src))
            sr = compute_derived_subject(
                source_srs,
                target_exam,
                ss,
                missing_source_policy=cfg.missing_source_policy,
            )
            subj_results.append(sr)
        else:
            s_cfg = _subj_cfg_for_exam(ss, target_exam)
            if not s_cfg.components:
                continue
            ex_marks = data.marks.get(target_exam.exam_type_id, {}).get(ss.subject_id, {})
            parts = {
                code: ComponentMarkInput(p.marks_obtained, p.mark_status)
                for code, p in ex_marks.items()
            }
            subj_results.append(compute_subject(parts, s_cfg))

    overall = compute_exam_overall(
        subj_results,
        ExamOverallConfig(
            grade_scale=cfg.overall_scale,
            rounding_mode=cfg.rounding_mode,
            decimal_places=cfg.percent_decimals,
        ),
    )

    return {
        "subjects": [
            {
                "subject_id": sr.subject_id,
                "marks_obtained": float(sr.marks_obtained) if sr.marks_obtained is not None else None,
                "total_marks": float(sr.total_marks),
                "percentage": float(sr.percentage) if sr.percentage is not None else None,
                "grade": sr.grade,
                "remark": sr.remark,
                "status": sr.status,
            }
            for sr in subj_results
        ],
        "overall": {
            "total_obtained": float(overall.total_obtained) if overall.total_obtained is not None else None,
            "total_max": float(overall.total_max),
            "percentage": float(overall.percentage) if overall.percentage is not None else None,
            "grade": overall.grade,
            "remark": overall.remark,
            "result_status": overall.result_status,
        },
    }


@router.get("/{scheme_id}/preview")
async def preview_scheme_on_class(
    scheme_id: int,
    class_id: int = Query(...),
    exam_type_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    cfg = _to_scheme_config(scheme)
    comp = await compute_class_exam_results(
        db,
        class_id,
        exam_type_id,
        academic_year=scheme.academic_year,
        scheme_override=cfg,
    )
    if comp.school_class is None:
        raise HTTPException(status_code=404, detail="Class not found")

    students_out = []
    for student in comp.students:
        ov = comp.overall_results[student.id]
        students_out.append(
            {
                "student_id": student.id,
                "roll_no": student.roll_no or "",
                "name": student.name,
                "total_obtained": float(ov.total_obtained) if ov.total_obtained is not None else None,
                "total_max": float(ov.total_max),
                "percentage": float(ov.percentage) if ov.percentage is not None else None,
                "grade": ov.grade,
                "remark": ov.remark,
                "result_status": ov.result_status,
                "rank": comp.ranks.get(student.id),
                "subjects": [
                    {
                        "subject_id": s.id,
                        "subject_name": s.subject_name,
                        "marks_obtained": (
                            float(comp.subject_results[(student.id, s.id)].marks_obtained)
                            if comp.subject_results[(student.id, s.id)].marks_obtained is not None
                            else None
                        ),
                        "total_marks": float(comp.subject_results[(student.id, s.id)].total_marks),
                        "percentage": (
                            float(comp.subject_results[(student.id, s.id)].percentage)
                            if comp.subject_results[(student.id, s.id)].percentage is not None
                            else None
                        ),
                        "grade": comp.subject_results[(student.id, s.id)].grade,
                        "status": comp.subject_results[(student.id, s.id)].status,
                    }
                    for s in comp.subjects
                ],
            }
        )
    return {"scheme_id": scheme.id, "status": scheme.status, "students": students_out}
