from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.api.deps import require_admin
from app.core.date_utils import get_current_academic_year
from app.database import get_db
from app.models.exam_type import ExamType
from app.models.result_scheme import (
    GradeBand,
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeExamSource,
    SchemeSubject,
    SchemeSubjectGroup,
)
from app.models.school_class import SchoolClass, class_subjects
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.schemas.result_scheme import (
    AcademicYearsResponse,
    BulkAddComponentRequest,
    CopyExamComponentsRequest,
    FinalResultConfigRequest,
    QuickSetupRequest,
    RolloverCreatedItem,
    RolloverRequest,
    RolloverResponse,
    RolloverSkippedItem,
    ResultSchemeCreate,
    ResultSchemeDetailResponse,
    ResultSchemeSummaryResponse,
    ResultSchemeUpdate,
    SchemeComponentsReplaceRequest,
    SchemeCopyRequest,
    SchemeExamsReplaceRequest,
    SchemeSubjectGroupCreate,
    SchemeSubjectGroupUpdate,
    SchemeSubjectsReplaceRequest,
    SchemeValidationResponse,
    StandardSubjectResponse,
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
    compute_subject_group,
)
from app.services.result_engine.scheme_loader import (
    _to_scheme_config,
    invalidate_active_scheme_cache,
    is_unit_exam_type,
    sort_scheme_subjects_read_time,
    subject_code_sort_key,
)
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
            selectinload(ResultScheme.subject_groups),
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
                "show_pass_fail": bool(getattr(se, "show_pass_fail", True)),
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
        subjects=sort_scheme_subjects_read_time(list(scheme.subjects)),
        groups=sorted(
            list(getattr(scheme, "subject_groups", []) or []),
            key=lambda g: (g.display_order, g.id),
        ),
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


_SEM1_NAMES = {"semester 1", "sem 1", "sem i", "semester i"}
_SEM2_NAMES = {"semester 2", "sem 2", "sem ii", "semester ii"}
_ANNUAL_NAMES = {"annual", "final"}


def _norm_name(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _subject_sort_key(code: str, name: str, subject_id: int) -> tuple[int, int]:
    return subject_code_sort_key(code, subject_id)


async def _get_standard_subjects_data(
    db: AsyncSession, class_name: str
) -> list[StandardSubjectResponse]:
    classes = list(
        (
            await db.scalars(
                select(SchoolClass)
                .where(SchoolClass.class_name == class_name)
                .order_by(SchoolClass.division)
            )
        ).all()
    )
    if not classes:
        return []

    class_ids = [c.id for c in classes]
    div_by_class_id = {c.id: c.division for c in classes}

    rows = (
        await db.execute(
            select(class_subjects.c.subject_id, class_subjects.c.class_id, Subject)
            .join(Subject, Subject.id == class_subjects.c.subject_id)
            .where(class_subjects.c.class_id.in_(class_ids))
        )
    ).all()

    by_subject: dict[int, dict] = {}
    for sid, cid, subj in rows:
        entry = by_subject.get(sid)
        if entry is None:
            entry = {
                "subject_id": subj.id,
                "subject_name": subj.subject_name,
                "code": subj.code,
                "divisions": [],
            }
            by_subject[sid] = entry
        div = div_by_class_id.get(cid)
        if div and div not in entry["divisions"]:
            entry["divisions"].append(div)

    items = [
        StandardSubjectResponse(
            subject_id=v["subject_id"],
            subject_name=v["subject_name"],
            code=v["code"],
            divisions=sorted(v["divisions"]),
        )
        for v in by_subject.values()
    ]
    items.sort(key=lambda item: _subject_sort_key(item.code, item.subject_name, item.subject_id))
    return items


async def _sync_draft_standard_subjects(db: AsyncSession, scheme: ResultScheme) -> None:
    if scheme.status != "DRAFT":
        return
    std_subjects = await _get_standard_subjects_data(db, scheme.class_name)
    std_by_id = {item.subject_id: item for item in std_subjects}

    existing_rows = list(
        (
            await db.scalars(
                select(SchemeSubject)
                .options(joinedload(SchemeSubject.subject))
                .where(SchemeSubject.scheme_id == scheme.id)
            )
        ).all()
    )
    # Fix any existing DRAFT rows whose display_order is 0 using main-first order
    if existing_rows and any(ss.display_order == 0 for ss in existing_rows):
        ordered_existing = sorted(
            existing_rows,
            key=lambda ss: (
                ss.display_order if ss.display_order > 0 else 999999,
                subject_code_sort_key(
                    ss.subject.code if ss.subject else None, ss.subject_id
                ),
            ),
        )
        for idx, ss in enumerate(ordered_existing, start=1):
            if ss.display_order == 0:
                ss.display_order = idx

    if not std_subjects:
        return

    existing_ids = {ss.subject_id for ss in existing_rows}
    next_order = max((ss.display_order for ss in existing_rows), default=0)

    ordered_std = sorted(
        std_subjects,
        key=lambda item: subject_code_sort_key(item.code, item.subject_id),
    )
    std_clean = scheme.class_name.strip()
    is_middle_activity_std = std_clean in {"6", "7", "8"}
    is_std_9 = std_clean == "9"
    for item in ordered_std:
        if item.subject_id in existing_ids:
            continue
        next_order += 1
        code_upper = (item.code or "").strip().upper()
        default_kind = (
            "GRADE_ONLY"
            if (is_std_9 and code_upper in {"WS", "RSP", "PE"})
            else "SCORED"
        )
        default_counts_in_total = default_kind != "GRADE_ONLY"
        default_counts_in_pass = (
            False
            if default_kind == "GRADE_ONLY"
            else not (
                is_middle_activity_std and code_upper in {"KALAA", "KARY", "SHAR", "DRAW"}
            )
        )
        default_show_grade = (
            False
            if (scheme.class_name in {"9", "10"} and default_kind == "SCORED")
            else True
        )
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=item.subject_id,
                kind=default_kind,
                counts_in_total=default_counts_in_total,
                pass_marks=None,
                counts_in_pass=default_counts_in_pass,
                show_grade=default_show_grade,
                display_order=next_order,
            )
        )


@router.get("/academic-years", response_model=AcademicYearsResponse)
async def get_academic_years(db: AsyncSession = Depends(get_db)):
    current_year = get_current_academic_year()
    try:
        start_yr = int(current_year.split("-")[0])
    except (ValueError, IndexError):
        start_yr = 2026
    generated = {f"{y}-{(y + 1) % 100:02d}" for y in range(start_yr - 1, start_yr + 4)}
    db_years = set(
        (await db.scalars(select(ResultScheme.academic_year).distinct())).all()
    )
    all_years = sorted({y for y in (generated | db_years) if y})
    return AcademicYearsResponse(current_year=current_year, years=all_years)


@router.get("/standard-subjects", response_model=List[StandardSubjectResponse])
async def get_standard_subjects(
    class_name: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
):
    return await _get_standard_subjects_data(db, class_name)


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
    await db.flush()
    await _sync_draft_standard_subjects(db, scheme)
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


_SEED_DIR = Path(__file__).resolve().parent.parent.parent / "seed"


@router.post("/quick-setup", response_model=ResultSchemeDetailResponse, status_code=status.HTTP_201_CREATED)
async def quick_setup_result_scheme(
    data: QuickSetupRequest,
    admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a complete DRAFT rulebook for a standard from its YAML preset in one transaction."""
    class_name = data.class_name.strip()
    acad_year = (data.academic_year or get_current_academic_year()).strip()

    existing_draft = (
        await db.scalars(
            select(ResultScheme).where(
                ResultScheme.class_name == class_name,
                ResultScheme.academic_year == acad_year,
                ResultScheme.status == "DRAFT",
            )
        )
    ).first()
    if existing_draft is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A DRAFT rulebook already exists for Std {class_name} ({acad_year}). Open it to edit instead.",
        )

    preset_path = _SEED_DIR / "rulebooks" / f"std_{class_name}.yaml"
    if not preset_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No Quick setup preset found for Std {class_name}.",
        )
    spec = yaml.safe_load(preset_path.read_text(encoding="utf-8")) or {}

    # Match subjects strictly by code against class_subjects for this standard (never by name).
    std_subjects = await _get_standard_subjects_data(db, class_name)
    by_code: dict[str, StandardSubjectResponse] = {}
    for item in std_subjects:
        c = (item.code or "").strip().upper()
        if c and c not in by_code:
            by_code[c] = item

    matched_subjects: list[tuple[dict, StandardSubjectResponse]] = []
    missing_labels: list[str] = []
    for subj_spec in spec.get("subjects", []):
        codes_to_try = [str(subj_spec.get("code") or "").strip().upper()] + [
            str(ac).strip().upper() for ac in (subj_spec.get("alt_codes") or [])
        ]
        found = next((by_code[c] for c in codes_to_try if c and c in by_code), None)
        if found is None:
            if not subj_spec.get("optional", False):
                code_disp = str(subj_spec.get("code") or "").strip().upper()
                name_disp = str(subj_spec.get("name") or code_disp)
                missing_labels.append(f"{name_disp} ({code_disp})" if code_disp else name_disp)
            continue
        matched_subjects.append((subj_spec, found))

    if missing_labels:
        raise HTTPException(
            status_code=400,
            detail=f"Add these subjects in Class-Subject first: {', '.join(missing_labels)}",
        )

    # Create only missing grading scales referenced by this preset
    scales_path = _SEED_DIR / "grade_scales.yaml"
    scale_specs = (
        (yaml.safe_load(scales_path.read_text(encoding="utf-8")) or {}).get("scales", [])
        if scales_path.exists()
        else []
    )
    scale_spec_by_name = {str(sc["name"]).strip().upper(): sc for sc in scale_specs}

    needed_scale_names: list[str] = []
    if spec.get("overall_scale"):
        needed_scale_names.append(str(spec["overall_scale"]).strip())
    for ex_spec in spec.get("exams", []):
        if ex_spec.get("enabled", True) and ex_spec.get("grade_scale"):
            needed_scale_names.append(str(ex_spec["grade_scale"]).strip())
    for subj_spec, _ in matched_subjects:
        if subj_spec.get("grade_scale"):
            needed_scale_names.append(str(subj_spec["grade_scale"]).strip())

    existing_scales = list((await db.scalars(select(GradingScale))).all())
    scale_by_upper = {s.name.strip().upper(): s for s in existing_scales}

    for sc_name in dict.fromkeys(needed_scale_names):
        sc_upper = sc_name.upper()
        if sc_upper in scale_by_upper:
            continue
        sc_spec = scale_spec_by_name.get(sc_upper)
        if sc_spec is None:
            continue
        new_scale = GradingScale(name=sc_spec["name"], basis=sc_spec["basis"])
        db.add(new_scale)
        await db.flush()
        for b_idx, b in enumerate(sc_spec.get("bands", []), start=1):
            db.add(
                GradeBand(
                    scale_id=new_scale.id,
                    grade=b["grade"],
                    min_value=Decimal(str(b["min_value"])),
                    remark=b.get("remark"),
                    grade_point=(
                        Decimal(str(b["grade_point"]))
                        if b.get("grade_point") is not None
                        else None
                    ),
                    is_fail=bool(b.get("is_fail", False)),
                    sort_order=int(b.get("sort_order", b_idx)),
                )
            )
        scale_by_upper[sc_upper] = new_scale

    # Ensure required ExamTypes exist
    all_ets = list((await db.scalars(select(ExamType).order_by(ExamType.id))).all())
    et_by_norm = {_norm_name(et.name): et for et in all_ets}

    enabled_exams = [e for e in spec.get("exams", []) if e.get("enabled", True)]
    for ex_spec in enabled_exams:
        ex_name = str(ex_spec["exam_type"]).strip()
        ex_norm = _norm_name(ex_name)
        if ex_norm not in et_by_norm:
            cat = "UNIT" if is_unit_exam_type(ex_name, None) else "SEMESTER"
            new_et = ExamType(name=ex_name, weightage=1.0, category=cat)
            db.add(new_et)
            await db.flush()
            et_by_norm[ex_norm] = new_et

    version = await _next_version(db, class_name, acad_year)
    overall_scale_name = spec.get("overall_scale")
    overall_scale = (
        scale_by_upper.get(str(overall_scale_name).strip().upper())
        if overall_scale_name
        else None
    )

    scheme = ResultScheme(
        class_name=class_name,
        academic_year=acad_year,
        version=version,
        name=spec.get("name") or f"Std {class_name} ({acad_year}) v{version}",
        status="DRAFT",
        overall_scale_id=overall_scale.id if overall_scale else None,
        pass_percent=Decimal(str(spec.get("pass_percent", 35))),
        percent_decimals=int(spec.get("percent_decimals", 2)),
        rounding_mode=spec.get("rounding_mode", "HALF_UP"),
        rank_scope=spec.get("rank_scope", "SECTION"),
        rank_basis=spec.get("rank_basis", "PERCENT"),
        rank_include_failed=bool(spec.get("rank_include_failed", True)),
        missing_source_policy=spec.get("missing_source_policy", "USE_AVAILABLE"),
        created_by=admin.id,
    )
    db.add(scheme)
    await db.flush()

    scheme_exam_by_norm: dict[str, SchemeExam] = {}
    direct_exams_with_flag: list[tuple[SchemeExam, bool]] = []
    for idx, ex_spec in enumerate(enabled_exams, start=1):
        ex_name = str(ex_spec["exam_type"]).strip()
        ex_norm = _norm_name(ex_name)
        et = et_by_norm[ex_norm]
        ex_scale_name = ex_spec.get("grade_scale")
        ex_scale = (
            scale_by_upper.get(str(ex_scale_name).strip().upper())
            if ex_scale_name
            else None
        )
        is_unit = is_unit_exam_type(et.name, et.category)
        se = SchemeExam(
            scheme_id=scheme.id,
            exam_type_id=et.id,
            kind=ex_spec.get("kind", "DIRECT"),
            display_order=int(ex_spec.get("display_order", idx)),
            method=ex_spec.get("method"),
            normalize_to=(
                Decimal(str(ex_spec["normalize_to"]))
                if ex_spec.get("normalize_to") is not None
                else None
            ),
            best_of_n=ex_spec.get("best_of_n"),
            subject_round_decimals=ex_spec.get("subject_round_decimals"),
            subject_round_mode=ex_spec.get("subject_round_mode"),
            is_final=bool(ex_spec.get("is_final", False)),
            show_pass_fail=bool(ex_spec.get("show_pass_fail", not is_unit)),
            grade_scale_id=ex_scale.id if ex_scale else None,
            pass_marks=(
                Decimal(str(ex_spec["pass_marks"]))
                if ex_spec.get("pass_marks") is not None
                else None
            ),
        )
        db.add(se)
        await db.flush()
        scheme_exam_by_norm[ex_norm] = se
        if se.kind == "DIRECT":
            direct_exams_with_flag.append((se, is_unit))

    for ex_spec in enabled_exams:
        if ex_spec.get("kind") == "DERIVED":
            derived_se = scheme_exam_by_norm[_norm_name(str(ex_spec["exam_type"]))]
            for src_item in ex_spec.get("sources", []):
                src_name = src_item["exam_type"] if isinstance(src_item, dict) else str(src_item)
                weight = (
                    Decimal(str(src_item["weight"]))
                    if isinstance(src_item, dict) and src_item.get("weight") is not None
                    else None
                )
                src_se = scheme_exam_by_norm.get(_norm_name(src_name))
                if src_se is not None:
                    db.add(
                        SchemeExamSource(
                            derived_exam_id=derived_se.id,
                            source_exam_id=src_se.id,
                            weight=weight,
                        )
                    )

    # Create groups (only if >= 2 matched members belong to that group)
    group_by_code: dict[str, SchemeSubjectGroup] = {}
    for g_idx, grp_spec in enumerate(spec.get("groups", []), start=1):
        grp_code = str(grp_spec["code"]).strip().upper()
        grp_members = [
            1
            for subj_spec, _ in matched_subjects
            if str(subj_spec.get("group_code") or "").strip().upper() == grp_code
        ]
        if len(grp_members) < 2:
            continue
        grp = SchemeSubjectGroup(
            scheme_id=scheme.id,
            code=grp_code,
            name_en=grp_spec["name_en"],
            name_mr=grp_spec.get("name_mr"),
            counts_in_total=bool(grp_spec.get("counts_in_total", True)),
            counts_in_pass=bool(grp_spec.get("counts_in_pass", True)),
            pass_percent=(
                Decimal(str(grp_spec["pass_percent"]))
                if grp_spec.get("pass_percent") is not None
                else None
            ),
            pass_marks=(
                Decimal(str(grp_spec["pass_marks"]))
                if grp_spec.get("pass_marks") is not None
                else None
            ),
            display_order=int(grp_spec.get("display_order", g_idx)),
        )
        db.add(grp)
        await db.flush()
        group_by_code[grp_code] = grp

    for idx, (subj_spec, std_item) in enumerate(matched_subjects, start=1):
        subj_scale_name = subj_spec.get("grade_scale")
        subj_scale = (
            scale_by_upper.get(str(subj_scale_name).strip().upper())
            if subj_scale_name
            else None
        )
        grp_code = str(subj_spec.get("group_code") or "").strip().upper()
        grp_obj = group_by_code.get(grp_code) if grp_code else None

        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=std_item.subject_id,
                kind=subj_spec.get("kind", "SCORED"),
                slot_code=subj_spec.get("slot_code"),
                counts_in_total=bool(subj_spec.get("counts_in_total", True)),
                max_marks=(
                    Decimal(str(subj_spec["max_marks"]))
                    if subj_spec.get("max_marks") is not None
                    else None
                ),
                pass_percent=(
                    Decimal(str(subj_spec["pass_percent"]))
                    if subj_spec.get("pass_percent") is not None
                    else None
                ),
                pass_marks=(
                    Decimal(str(subj_spec["pass_marks"]))
                    if subj_spec.get("pass_marks") is not None
                    else None
                ),
                counts_in_pass=bool(subj_spec.get("counts_in_pass", True)),
                show_grade=(
                    True
                    if subj_spec.get("kind", "SCORED") == "GRADE_ONLY"
                    else bool(subj_spec.get("show_grade", True))
                ),
                grade_scale_id=subj_scale.id if subj_scale else None,
                group_id=grp_obj.id if grp_obj else None,
                display_order=int(subj_spec.get("display_order", idx)),
            )
        )

        for se, is_unit in direct_exams_with_flag:
            comp_list = (
                subj_spec.get("unit_components", [])
                if (is_unit and "unit_components" in subj_spec)
                else subj_spec.get("components", [])
            )
            for c_idx, comp_spec in enumerate(comp_list, start=1):
                db.add(
                    SchemeComponent(
                        scheme_exam_id=se.id,
                        subject_id=std_item.subject_id,
                        code=comp_spec["code"],
                        display_label=comp_spec.get("label", comp_spec["code"]),
                        max_marks=Decimal(str(comp_spec["max_marks"])),
                        include_in_total=bool(comp_spec.get("include_in_total", True)),
                        include_in_pass=bool(comp_spec.get("include_in_pass", True)),
                        is_required=bool(comp_spec.get("is_required", True)),
                        display_order=int(comp_spec.get("display_order", c_idx)),
                    )
                )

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


async def _create_scheme_copy_from_source(
    db: AsyncSession,
    src: ResultScheme,
    *,
    target_class: str,
    target_year: str,
    admin_id: int,
    name: Optional[str] = None,
    change_note: Optional[str] = None,
) -> ResultScheme:
    version = await _next_version(db, target_class, target_year)

    new_scheme = ResultScheme(
        class_name=target_class,
        academic_year=target_year,
        version=version,
        name=name or f"Std {target_class} ({target_year}) v{version}",
        status="DRAFT",
        overall_scale_id=src.overall_scale_id,
        pass_percent=src.pass_percent,
        percent_decimals=src.percent_decimals,
        rounding_mode=src.rounding_mode,
        rank_scope=src.rank_scope,
        rank_basis=src.rank_basis,
        rank_include_failed=src.rank_include_failed,
        missing_source_policy=src.missing_source_policy,
        change_note=change_note,
        created_by=admin_id,
    )
    db.add(new_scheme)
    await db.flush()

    group_id_map: dict[int, int] = {}
    for sg in sorted(list(getattr(src, "subject_groups", []) or []), key=lambda g: (g.display_order, g.id)):
        new_sg = SchemeSubjectGroup(
            scheme_id=new_scheme.id,
            code=sg.code,
            name_en=sg.name_en,
            name_mr=sg.name_mr,
            counts_in_total=sg.counts_in_total,
            counts_in_pass=sg.counts_in_pass,
            pass_percent=sg.pass_percent,
            pass_marks=sg.pass_marks,
            display_order=sg.display_order,
        )
        db.add(new_sg)
        await db.flush()
        group_id_map[sg.id] = new_sg.id

    ordered_src_subjects = sorted(
        src.subjects,
        key=lambda ss: subject_code_sort_key(
            ss.subject.code if ss.subject else None, ss.subject_id, ss.kind
        ),
    )
    for idx, ss in enumerate(ordered_src_subjects, start=1):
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
                show_grade=True if ss.kind == "GRADE_ONLY" else bool(ss.show_grade),
                grade_scale_id=ss.grade_scale_id,
                group_id=group_id_map.get(ss.group_id) if ss.group_id else None,
                display_order=idx,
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
            show_pass_fail=bool(getattr(se, "show_pass_fail", True)),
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

    await db.flush()
    await _sync_draft_standard_subjects(db, new_scheme)
    return new_scheme


@router.post("/rollover", response_model=RolloverResponse)
async def rollover_result_schemes(
    data: RolloverRequest,
    admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create DRAFT copies in to_year for every standard with a valid ACTIVE rulebook in from_year."""
    from_year = data.from_year.strip()
    to_year = data.to_year.strip()
    if from_year == to_year:
        raise HTTPException(status_code=400, detail="from_year and to_year must differ")

    active_sources = list(
        (
            await db.scalars(
                select(ResultScheme).where(
                    ResultScheme.academic_year == from_year,
                    ResultScheme.status == "ACTIVE",
                )
            )
        ).all()
    )
    active_sources.sort(
        key=lambda s: (0, int(s.class_name)) if s.class_name.isdigit() else (1, s.class_name)
    )

    existing_to_classes = set(
        (
            await db.scalars(
                select(ResultScheme.class_name).where(ResultScheme.academic_year == to_year)
            )
        ).all()
    )

    created: list[RolloverCreatedItem] = []
    skipped: list[RolloverSkippedItem] = []

    for src_summary in active_sources:
        cname = src_summary.class_name
        if cname in existing_to_classes:
            skipped.append(
                RolloverSkippedItem(
                    class_name=cname,
                    source_scheme_id=src_summary.id,
                    reason=f"Already has a rulebook in {to_year}",
                )
            )
            continue

        src_detail = await _load_scheme_detail(db, src_summary.id)
        validation = await _run_scheme_validation(db, src_detail)
        if not validation.valid:
            skipped.append(
                RolloverSkippedItem(
                    class_name=cname,
                    source_scheme_id=src_detail.id,
                    reason="; ".join(validation.errors) or "Validation failed",
                )
            )
            continue

        new_scheme = await _create_scheme_copy_from_source(
            db,
            src_detail,
            target_class=cname,
            target_year=to_year,
            admin_id=admin.id,
            change_note=f"Rolled over from {from_year} v{src_detail.version}",
        )
        created.append(
            RolloverCreatedItem(
                class_name=cname,
                source_scheme_id=src_detail.id,
                new_scheme_id=new_scheme.id,
                version=new_scheme.version,
            )
        )

    await db.commit()
    return RolloverResponse(
        from_year=from_year,
        to_year=to_year,
        created=created,
        skipped=skipped,
    )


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
    new_scheme = await _create_scheme_copy_from_source(
        db,
        src,
        target_class=target_class,
        target_year=target_year,
        admin_id=admin.id,
        name=req.name,
        change_note=req.change_note,
    )
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, new_scheme.id))


@router.post("/{scheme_id}/sync-subjects", response_model=ResultSchemeDetailResponse)
async def sync_draft_scheme_subjects(
    scheme_id: int,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)
    await _sync_draft_standard_subjects(db, scheme)
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


_SEED_DIR = Path(__file__).resolve().parent.parent.parent / "seed"


@router.post("/quick-setup", response_model=ResultSchemeDetailResponse, status_code=status.HTTP_201_CREATED)
async def quick_setup_result_scheme(
    data: QuickSetupRequest,
    admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a complete DRAFT rulebook for a standard from its YAML preset in one transaction."""
    class_name = data.class_name.strip()
    acad_year = (data.academic_year or get_current_academic_year()).strip()

    existing_draft = (
        await db.scalars(
            select(ResultScheme).where(
                ResultScheme.class_name == class_name,
                ResultScheme.academic_year == acad_year,
                ResultScheme.status == "DRAFT",
            )
        )
    ).first()
    if existing_draft is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A DRAFT rulebook already exists for Std {class_name} ({acad_year}). Open it to edit instead.",
        )

    preset_path = _SEED_DIR / "rulebooks" / f"std_{class_name}.yaml"
    if not preset_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No Quick setup preset found for Std {class_name}.",
        )
    spec = yaml.safe_load(preset_path.read_text(encoding="utf-8")) or {}

    # Match subjects strictly by code against class_subjects for this standard (never by name).
    std_subjects = await _get_standard_subjects_data(db, class_name)
    by_code: dict[str, StandardSubjectResponse] = {}
    for item in std_subjects:
        c = (item.code or "").strip().upper()
        if c and c not in by_code:
            by_code[c] = item

    matched_subjects: list[tuple[dict, StandardSubjectResponse]] = []
    missing_labels: list[str] = []
    for subj_spec in spec.get("subjects", []):
        codes_to_try = [str(subj_spec.get("code") or "").strip().upper()] + [
            str(ac).strip().upper() for ac in (subj_spec.get("alt_codes") or [])
        ]
        found = next((by_code[c] for c in codes_to_try if c and c in by_code), None)
        if found is None:
            if not subj_spec.get("optional", False):
                code_disp = str(subj_spec.get("code") or "").strip().upper()
                name_disp = str(subj_spec.get("name") or code_disp)
                missing_labels.append(f"{name_disp} ({code_disp})" if code_disp else name_disp)
            continue
        matched_subjects.append((subj_spec, found))

    if missing_labels:
        raise HTTPException(
            status_code=400,
            detail=f"Add these subjects in Class-Subject first: {', '.join(missing_labels)}",
        )

    # Create only missing grading scales referenced by this preset
    scales_path = _SEED_DIR / "grade_scales.yaml"
    scale_specs = (
        (yaml.safe_load(scales_path.read_text(encoding="utf-8")) or {}).get("scales", [])
        if scales_path.exists()
        else []
    )
    scale_spec_by_name = {str(sc["name"]).strip().upper(): sc for sc in scale_specs}

    needed_scale_names: list[str] = []
    if spec.get("overall_scale"):
        needed_scale_names.append(str(spec["overall_scale"]).strip())
    for ex_spec in spec.get("exams", []):
        if ex_spec.get("enabled", True) and ex_spec.get("grade_scale"):
            needed_scale_names.append(str(ex_spec["grade_scale"]).strip())
    for subj_spec, _ in matched_subjects:
        if subj_spec.get("grade_scale"):
            needed_scale_names.append(str(subj_spec["grade_scale"]).strip())

    existing_scales = list((await db.scalars(select(GradingScale))).all())
    scale_by_upper = {s.name.strip().upper(): s for s in existing_scales}

    for sc_name in dict.fromkeys(needed_scale_names):
        sc_upper = sc_name.upper()
        if sc_upper in scale_by_upper:
            continue
        sc_spec = scale_spec_by_name.get(sc_upper)
        if sc_spec is None:
            continue
        new_scale = GradingScale(name=sc_spec["name"], basis=sc_spec["basis"])
        db.add(new_scale)
        await db.flush()
        for b_idx, b in enumerate(sc_spec.get("bands", []), start=1):
            db.add(
                GradeBand(
                    scale_id=new_scale.id,
                    grade=b["grade"],
                    min_value=Decimal(str(b["min_value"])),
                    remark=b.get("remark"),
                    grade_point=(
                        Decimal(str(b["grade_point"]))
                        if b.get("grade_point") is not None
                        else None
                    ),
                    is_fail=bool(b.get("is_fail", False)),
                    sort_order=int(b.get("sort_order", b_idx)),
                )
            )
        scale_by_upper[sc_upper] = new_scale

    # Ensure required ExamTypes exist
    all_ets = list((await db.scalars(select(ExamType).order_by(ExamType.id))).all())
    et_by_norm = {_norm_name(et.name): et for et in all_ets}

    enabled_exams = [e for e in spec.get("exams", []) if e.get("enabled", True)]
    for ex_spec in enabled_exams:
        ex_name = str(ex_spec["exam_type"]).strip()
        ex_norm = _norm_name(ex_name)
        if ex_norm not in et_by_norm:
            cat = "UNIT" if is_unit_exam_type(ex_name, None) else "SEMESTER"
            new_et = ExamType(name=ex_name, weightage=1.0, category=cat)
            db.add(new_et)
            await db.flush()
            et_by_norm[ex_norm] = new_et

    version = await _next_version(db, class_name, acad_year)
    overall_scale_name = spec.get("overall_scale")
    overall_scale = (
        scale_by_upper.get(str(overall_scale_name).strip().upper())
        if overall_scale_name
        else None
    )

    scheme = ResultScheme(
        class_name=class_name,
        academic_year=acad_year,
        version=version,
        name=spec.get("name") or f"Std {class_name} ({acad_year}) v{version}",
        status="DRAFT",
        overall_scale_id=overall_scale.id if overall_scale else None,
        pass_percent=Decimal(str(spec.get("pass_percent", 35))),
        percent_decimals=int(spec.get("percent_decimals", 2)),
        rounding_mode=spec.get("rounding_mode", "HALF_UP"),
        rank_scope=spec.get("rank_scope", "SECTION"),
        rank_basis=spec.get("rank_basis", "PERCENT"),
        rank_include_failed=bool(spec.get("rank_include_failed", True)),
        missing_source_policy=spec.get("missing_source_policy", "USE_AVAILABLE"),
        created_by=admin.id,
    )
    db.add(scheme)
    await db.flush()

    scheme_exam_by_norm: dict[str, SchemeExam] = {}
    direct_exams_with_flag: list[tuple[SchemeExam, bool]] = []
    for idx, ex_spec in enumerate(enabled_exams, start=1):
        ex_name = str(ex_spec["exam_type"]).strip()
        ex_norm = _norm_name(ex_name)
        et = et_by_norm[ex_norm]
        ex_scale_name = ex_spec.get("grade_scale")
        ex_scale = (
            scale_by_upper.get(str(ex_scale_name).strip().upper())
            if ex_scale_name
            else None
        )
        is_unit = is_unit_exam_type(et.name, et.category)
        se = SchemeExam(
            scheme_id=scheme.id,
            exam_type_id=et.id,
            kind=ex_spec.get("kind", "DIRECT"),
            display_order=int(ex_spec.get("display_order", idx)),
            method=ex_spec.get("method"),
            normalize_to=(
                Decimal(str(ex_spec["normalize_to"]))
                if ex_spec.get("normalize_to") is not None
                else None
            ),
            best_of_n=ex_spec.get("best_of_n"),
            subject_round_decimals=ex_spec.get("subject_round_decimals"),
            subject_round_mode=ex_spec.get("subject_round_mode"),
            is_final=bool(ex_spec.get("is_final", False)),
            show_pass_fail=bool(ex_spec.get("show_pass_fail", not is_unit)),
            grade_scale_id=ex_scale.id if ex_scale else None,
            pass_marks=(
                Decimal(str(ex_spec["pass_marks"]))
                if ex_spec.get("pass_marks") is not None
                else None
            ),
        )
        db.add(se)
        await db.flush()
        scheme_exam_by_norm[ex_norm] = se
        if se.kind == "DIRECT":
            direct_exams_with_flag.append((se, is_unit))

    for ex_spec in enabled_exams:
        if ex_spec.get("kind") == "DERIVED":
            derived_se = scheme_exam_by_norm[_norm_name(str(ex_spec["exam_type"]))]
            for src_item in ex_spec.get("sources", []):
                src_name = src_item["exam_type"] if isinstance(src_item, dict) else str(src_item)
                weight = (
                    Decimal(str(src_item["weight"]))
                    if isinstance(src_item, dict) and src_item.get("weight") is not None
                    else None
                )
                src_se = scheme_exam_by_norm.get(_norm_name(src_name))
                if src_se is not None:
                    db.add(
                        SchemeExamSource(
                            derived_exam_id=derived_se.id,
                            source_exam_id=src_se.id,
                            weight=weight,
                        )
                    )

    # Create groups (only if >= 2 matched members belong to that group)
    group_by_code: dict[str, SchemeSubjectGroup] = {}
    for g_idx, grp_spec in enumerate(spec.get("groups", []), start=1):
        grp_code = str(grp_spec["code"]).strip().upper()
        grp_members = [
            1
            for subj_spec, _ in matched_subjects
            if str(subj_spec.get("group_code") or "").strip().upper() == grp_code
        ]
        if len(grp_members) < 2:
            continue
        grp = SchemeSubjectGroup(
            scheme_id=scheme.id,
            code=grp_code,
            name_en=grp_spec["name_en"],
            name_mr=grp_spec.get("name_mr"),
            counts_in_total=bool(grp_spec.get("counts_in_total", True)),
            counts_in_pass=bool(grp_spec.get("counts_in_pass", True)),
            pass_percent=(
                Decimal(str(grp_spec["pass_percent"]))
                if grp_spec.get("pass_percent") is not None
                else None
            ),
            pass_marks=(
                Decimal(str(grp_spec["pass_marks"]))
                if grp_spec.get("pass_marks") is not None
                else None
            ),
            display_order=int(grp_spec.get("display_order", g_idx)),
        )
        db.add(grp)
        await db.flush()
        group_by_code[grp_code] = grp

    for idx, (subj_spec, std_item) in enumerate(matched_subjects, start=1):
        subj_scale_name = subj_spec.get("grade_scale")
        subj_scale = (
            scale_by_upper.get(str(subj_scale_name).strip().upper())
            if subj_scale_name
            else None
        )
        grp_code = str(subj_spec.get("group_code") or "").strip().upper()
        grp_obj = group_by_code.get(grp_code) if grp_code else None

        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=std_item.subject_id,
                kind=subj_spec.get("kind", "SCORED"),
                slot_code=subj_spec.get("slot_code"),
                counts_in_total=bool(subj_spec.get("counts_in_total", True)),
                max_marks=(
                    Decimal(str(subj_spec["max_marks"]))
                    if subj_spec.get("max_marks") is not None
                    else None
                ),
                pass_percent=(
                    Decimal(str(subj_spec["pass_percent"]))
                    if subj_spec.get("pass_percent") is not None
                    else None
                ),
                pass_marks=(
                    Decimal(str(subj_spec["pass_marks"]))
                    if subj_spec.get("pass_marks") is not None
                    else None
                ),
                counts_in_pass=bool(subj_spec.get("counts_in_pass", True)),
                show_grade=(
                    True
                    if subj_spec.get("kind", "SCORED") == "GRADE_ONLY"
                    else bool(subj_spec.get("show_grade", True))
                ),
                grade_scale_id=subj_scale.id if subj_scale else None,
                group_id=grp_obj.id if grp_obj else None,
                display_order=int(subj_spec.get("display_order", idx)),
            )
        )

        for se, is_unit in direct_exams_with_flag:
            comp_list = (
                subj_spec.get("unit_components", [])
                if (is_unit and "unit_components" in subj_spec)
                else subj_spec.get("components", [])
            )
            for c_idx, comp_spec in enumerate(comp_list, start=1):
                db.add(
                    SchemeComponent(
                        scheme_exam_id=se.id,
                        subject_id=std_item.subject_id,
                        code=comp_spec["code"],
                        display_label=comp_spec.get("label", comp_spec["code"]),
                        max_marks=Decimal(str(comp_spec["max_marks"])),
                        include_in_total=bool(comp_spec.get("include_in_total", True)),
                        include_in_pass=bool(comp_spec.get("include_in_pass", True)),
                        is_required=bool(comp_spec.get("is_required", True)),
                        display_order=int(comp_spec.get("display_order", c_idx)),
                    )
                )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.put("/{scheme_id}/final-result", response_model=ResultSchemeDetailResponse)
async def configure_final_result(
    scheme_id: int,
    data: FinalResultConfigRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    all_exam_types = list((await db.scalars(select(ExamType).order_by(ExamType.id))).all())
    et_by_id = {et.id: et for et in all_exam_types}
    et_by_norm = {_norm_name(et.name): et for et in all_exam_types}

    def _find_et(names: set[str]) -> Optional[ExamType]:
        for name in names:
            if name in et_by_norm:
                return et_by_norm[name]
        return None

    def _find_scheme_exam(names: set[str]) -> Optional[SchemeExam]:
        for se in scheme.exams:
            et = et_by_id.get(se.exam_type_id)
            if et and _norm_name(et.name) in names:
                return se
        return None

    if data.mode == "SEMESTER_2_ONLY":
        sem2_se = _find_scheme_exam(_SEM2_NAMES)
        if sem2_se is None:
            sem2_et = _find_et(_SEM2_NAMES)
            if sem2_et is None:
                raise HTTPException(
                    status_code=400,
                    detail="Semester 2 exam type not found. Enable or create Semester 2 first.",
                )
            sem2_se = SchemeExam(
                scheme_id=scheme.id,
                exam_type_id=sem2_et.id,
                kind="DIRECT",
                display_order=max((e.display_order for e in scheme.exams), default=0) + 1,
                is_final=False,
            )
            scheme.exams.append(sem2_se)
            await db.flush()

        for se in scheme.exams:
            se.is_final = False
        await db.flush()

        derived_annual = [
            se
            for se in scheme.exams
            if se.kind == "DERIVED"
            and se.exam_type_id in et_by_id
            and _norm_name(et_by_id[se.exam_type_id].name) in _ANNUAL_NAMES
        ]
        for ann in derived_annual:
            await db.delete(ann)
        await db.flush()

        sem2_se.is_final = True

    elif data.mode == "AVERAGE_SEM_1_2":
        sem1_se = _find_scheme_exam(_SEM1_NAMES)
        sem2_se = _find_scheme_exam(_SEM2_NAMES)
        if sem1_se is None or sem2_se is None:
            raise HTTPException(
                status_code=400,
                detail="Semester 1 and Semester 2 must be enabled in Step 1 first.",
            )

        annual_et = _find_et(_ANNUAL_NAMES)
        if annual_et is None:
            raise HTTPException(
                status_code=400,
                detail="Annual exam type does not exist. Create it first.",
            )

        for se in scheme.exams:
            se.is_final = False
        await db.flush()

        annual_se = next((e for e in scheme.exams if e.exam_type_id == annual_et.id), None)
        if annual_se is None:
            annual_se = SchemeExam(
                scheme_id=scheme.id,
                exam_type_id=annual_et.id,
                kind="DERIVED",
                display_order=max((e.display_order for e in scheme.exams), default=0) + 1,
                is_final=False,
            )
            scheme.exams.append(annual_se)
            await db.flush()

        annual_se.kind = "DERIVED"
        annual_se.method = "AVERAGE_MARKS"
        annual_se.normalize_to = None
        annual_se.best_of_n = None
        annual_se.subject_round_decimals = 0
        annual_se.subject_round_mode = "HALF_UP"
        annual_se.is_final = True
        await db.flush()

        await db.execute(
            delete(SchemeExamSource).where(SchemeExamSource.derived_exam_id == annual_se.id)
        )
        db.add(SchemeExamSource(derived_exam_id=annual_se.id, source_exam_id=sem1_se.id))
        db.add(SchemeExamSource(derived_exam_id=annual_se.id, source_exam_id=sem2_se.id))
        scheme.missing_source_policy = data.missing_source_policy or "USE_AVAILABLE"

    else:  # OTHER
        for se in scheme.exams:
            se.is_final = False
        await db.flush()

        if data.missing_source_policy is not None:
            scheme.missing_source_policy = data.missing_source_policy

        if data.method:
            target_et = (
                et_by_id.get(data.final_exam_type_id)
                if data.final_exam_type_id is not None
                else _find_et(_ANNUAL_NAMES)
            )
            if target_et is None:
                raise HTTPException(
                    status_code=400,
                    detail="Target exam type for derived final result not found.",
                )
            if is_unit_exam_type(target_et.name, target_et.category):
                raise HTTPException(
                    status_code=400,
                    detail="Unit test exams cannot be part of the final result.",
                )
            for src in data.sources:
                src_et = et_by_id.get(src.source_exam_type_id)
                if src_et and is_unit_exam_type(src_et.name, src_et.category):
                    raise HTTPException(
                        status_code=400,
                        detail="Unit test exams cannot be part of the final result.",
                    )
            derived_se = next((e for e in scheme.exams if e.exam_type_id == target_et.id), None)
            if derived_se is None:
                derived_se = SchemeExam(
                    scheme_id=scheme.id,
                    exam_type_id=target_et.id,
                    kind="DERIVED",
                    display_order=max((e.display_order for e in scheme.exams), default=0) + 1,
                    is_final=False,
                )
                scheme.exams.append(derived_se)
                await db.flush()

            derived_se.kind = "DERIVED"
            derived_se.method = data.method
            derived_se.normalize_to = data.normalize_to
            derived_se.best_of_n = data.best_of_n
            derived_se.subject_round_decimals = data.subject_round_decimals
            derived_se.subject_round_mode = data.subject_round_mode
            derived_se.is_final = True
            await db.flush()

            exam_by_et = {e.exam_type_id: e for e in scheme.exams}
            await db.execute(
                delete(SchemeExamSource).where(SchemeExamSource.derived_exam_id == derived_se.id)
            )
            for src in data.sources:
                src_se = exam_by_et.get(src.source_exam_type_id)
                if src_se is None:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Source exam_type_id {src.source_exam_type_id} is not in this scheme",
                    )
                db.add(
                    SchemeExamSource(
                        derived_exam_id=derived_se.id,
                        source_exam_id=src_se.id,
                        weight=src.weight,
                    )
                )
        elif data.final_exam_type_id is not None:
            target_et = et_by_id.get(data.final_exam_type_id)
            if target_et and is_unit_exam_type(target_et.name, target_et.category):
                raise HTTPException(
                    status_code=400,
                    detail="Unit test exams cannot be the final result exam.",
                )
            target_se = next(
                (e for e in scheme.exams if e.exam_type_id == data.final_exam_type_id), None
            )
            if target_se is None:
                raise HTTPException(
                    status_code=404,
                    detail="Selected final exam_type_id is not configured in this scheme",
                )
            target_se.is_final = True
        else:
            raise HTTPException(
                status_code=400,
                detail="Specify final_exam_type_id or derived method for OTHER mode.",
            )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.put("/{scheme_id}/exams", response_model=ResultSchemeDetailResponse)
async def replace_scheme_exams(
    scheme_id: int,
    data: SchemeExamsReplaceRequest,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    existing_by_et = {se.exam_type_id: se for se in scheme.exams}
    desired_et_ids = {ex.exam_type_id for ex in data.exams}

    # Clear is_final and sources first to avoid unique-index collisions during update.
    for se in scheme.exams:
        se.is_final = False
        await db.execute(
            delete(SchemeExamSource).where(SchemeExamSource.derived_exam_id == se.id)
        )
    await db.flush()

    for se in list(scheme.exams):
        if se.exam_type_id not in desired_et_ids:
            await db.delete(se)
    await db.flush()

    by_exam_type: dict[int, SchemeExam] = {}
    for ex in data.exams:
        se = existing_by_et.get(ex.exam_type_id)
        if se is not None:
            se.kind = ex.kind
            se.display_order = ex.display_order
            se.method = ex.method
            se.normalize_to = ex.normalize_to
            se.best_of_n = ex.best_of_n
            se.subject_round_decimals = ex.subject_round_decimals
            se.subject_round_mode = ex.subject_round_mode
            se.is_final = ex.is_final
            se.show_pass_fail = ex.show_pass_fail
            se.component_filter = ex.component_filter
            se.subject_filter = ex.subject_filter
            se.grade_scale_id = ex.grade_scale_id
            se.pass_marks = ex.pass_marks
        else:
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
                show_pass_fail=ex.show_pass_fail,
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

    valid_group_ids = {g.id for g in getattr(scheme, "subject_groups", []) or []}
    seen_subjects: set[int] = set()
    for s in data.subjects:
        if s.subject_id in seen_subjects:
            raise HTTPException(
                status_code=400,
                detail=f"Duplicate subject_id {s.subject_id} in rulebook subjects.",
            )
        seen_subjects.add(s.subject_id)
        if s.group_id is not None and s.group_id not in valid_group_ids:
            raise HTTPException(
                status_code=400,
                detail=f"group_id {s.group_id} does not belong to this rulebook.",
            )

    scheme.subjects.clear()
    await db.flush()

    for s in data.subjects:
        norm_slot = s.slot_code.strip().upper() if s.slot_code and s.slot_code.strip() else None
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.subject_id,
                kind=s.kind,
                slot_code=norm_slot,
                counts_in_total=s.counts_in_total,
                max_marks=s.max_marks,
                pass_percent=s.pass_percent,
                pass_marks=s.pass_marks,
                counts_in_pass=s.counts_in_pass,
                show_grade=True if s.kind == "GRADE_ONLY" else bool(s.show_grade),
                grade_scale_id=s.grade_scale_id,
                group_id=s.group_id,
                display_order=s.display_order,
            )
        )

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.post("/{scheme_id}/groups", response_model=ResultSchemeDetailResponse)
async def create_scheme_subject_group(
    scheme_id: int,
    data: SchemeSubjectGroupCreate,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    norm_code = data.code.strip().upper()
    if not norm_code:
        raise HTTPException(status_code=400, detail="Group code cannot be empty.")
    if any(g.code.strip().upper() == norm_code for g in scheme.subject_groups):
        raise HTTPException(
            status_code=400,
            detail=f"Group code '{norm_code}' already exists in this rulebook.",
        )

    subj_by_id = {ss.subject_id: ss for ss in scheme.subjects}
    member_ids = list(dict.fromkeys(data.member_subject_ids or []))
    for mid in member_ids:
        ss = subj_by_id.get(mid)
        if ss is None:
            raise HTTPException(
                status_code=400,
                detail=f"Subject {mid} is not in this rulebook.",
            )
        if ss.group_id is not None:
            raise HTTPException(
                status_code=400,
                detail=f"Subject '{ss.subject.subject_name if ss.subject else mid}' already belongs to another group.",
            )

    next_order = data.display_order or (
        max((g.display_order for g in scheme.subject_groups), default=0) + 1
    )
    sg = SchemeSubjectGroup(
        scheme_id=scheme.id,
        code=norm_code,
        name_en=data.name_en.strip(),
        name_mr=data.name_mr.strip() if data.name_mr and data.name_mr.strip() else None,
        counts_in_total=data.counts_in_total,
        counts_in_pass=data.counts_in_pass,
        pass_percent=data.pass_percent,
        pass_marks=data.pass_marks,
        display_order=next_order,
    )
    db.add(sg)
    await db.flush()

    for mid in member_ids:
        subj_by_id[mid].group_id = sg.id

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.put("/{scheme_id}/groups/{group_id}", response_model=ResultSchemeDetailResponse)
async def update_scheme_subject_group(
    scheme_id: int,
    group_id: int,
    data: SchemeSubjectGroupUpdate,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    sg = next((g for g in scheme.subject_groups if g.id == group_id), None)
    if sg is None:
        raise HTTPException(status_code=404, detail="Subject group not found in this rulebook")

    if data.code is not None:
        norm_code = data.code.strip().upper()
        if not norm_code:
            raise HTTPException(status_code=400, detail="Group code cannot be empty.")
        if any(g.id != group_id and g.code.strip().upper() == norm_code for g in scheme.subject_groups):
            raise HTTPException(
                status_code=400,
                detail=f"Group code '{norm_code}' already exists in this rulebook.",
            )
        sg.code = norm_code
    if data.name_en is not None:
        sg.name_en = data.name_en.strip()
    if data.name_mr is not None:
        sg.name_mr = data.name_mr.strip() if data.name_mr.strip() else None
    if data.counts_in_total is not None:
        sg.counts_in_total = data.counts_in_total
    if data.counts_in_pass is not None:
        sg.counts_in_pass = data.counts_in_pass
    if "pass_percent" in data.model_fields_set:
        sg.pass_percent = data.pass_percent
    if "pass_marks" in data.model_fields_set:
        sg.pass_marks = data.pass_marks
    if data.display_order is not None:
        sg.display_order = data.display_order

    if data.member_subject_ids is not None:
        subj_by_id = {ss.subject_id: ss for ss in scheme.subjects}
        member_ids = list(dict.fromkeys(data.member_subject_ids))
        for mid in member_ids:
            ss = subj_by_id.get(mid)
            if ss is None:
                raise HTTPException(status_code=400, detail=f"Subject {mid} is not in this rulebook.")
            if ss.group_id is not None and ss.group_id != group_id:
                raise HTTPException(
                    status_code=400,
                    detail=f"Subject '{ss.subject.subject_name if ss.subject else mid}' already belongs to another group.",
                )
        member_id_set = set(member_ids)
        for ss in scheme.subjects:
            if ss.group_id == group_id and ss.subject_id not in member_id_set:
                ss.group_id = None
        for mid in member_ids:
            subj_by_id[mid].group_id = group_id

    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.delete("/{scheme_id}/groups/{group_id}", response_model=ResultSchemeDetailResponse)
async def delete_scheme_subject_group(
    scheme_id: int,
    group_id: int,
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    sg = next((g for g in scheme.subject_groups if g.id == group_id), None)
    if sg is None:
        raise HTTPException(status_code=404, detail="Subject group not found in this rulebook")

    for ss in scheme.subjects:
        if ss.group_id == group_id:
            ss.group_id = None
    await db.flush()
    await db.delete(sg)
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.delete("/{scheme_id}/subjects/{subject_id}", response_model=ResultSchemeDetailResponse)
async def remove_scheme_subject(
    scheme_id: int,
    subject_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Remove an unassigned subject and its rulebook component definitions from a DRAFT rulebook.

    Never deletes any saved Result rows, and blocks removing subjects still assigned to the standard.
    """
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    ss = next((s for s in scheme.subjects if s.subject_id == subject_id), None)
    if ss is None:
        raise HTTPException(status_code=404, detail="Subject not found in this rulebook")

    std_subjects = await _get_standard_subjects_data(db, scheme.class_name)
    active_std_ids = {s.subject_id for s in std_subjects if s.divisions}
    if subject_id in active_std_ids:
        raise HTTPException(
            status_code=400,
            detail="Subject is still assigned to classes of this standard and cannot be removed.",
        )

    exam_ids = [se.id for se in scheme.exams]
    if exam_ids:
        await db.execute(
            delete(SchemeComponent).where(
                SchemeComponent.scheme_exam_id.in_(exam_ids),
                SchemeComponent.subject_id == subject_id,
            )
        )
    await db.delete(ss)
    await db.commit()
    return _detail_to_response(await _load_scheme_detail(db, scheme.id))


@router.put("/{scheme_id}/components", response_model=ResultSchemeDetailResponse)
async def replace_scheme_components(
    scheme_id: int,
    data: SchemeComponentsReplaceRequest,
    exam_type_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    scheme = await _load_scheme_detail(db, scheme_id)
    _ensure_draft(scheme)

    exam_by_type = {e.exam_type_id: e for e in scheme.exams}
    if exam_type_id is not None:
        target_se = exam_by_type.get(exam_type_id)
        if target_se is None:
            raise HTTPException(
                status_code=400,
                detail=f"exam_type_id {exam_type_id} is not configured in this scheme",
            )
        await db.execute(
            delete(SchemeComponent).where(SchemeComponent.scheme_exam_id == target_se.id)
        )
        await db.flush()
        components_to_insert = [c for c in data.components if c.exam_type_id == exam_type_id]
        if len(components_to_insert) != len(data.components):
            raise HTTPException(
                status_code=400,
                detail=f"All components must belong to exam_type_id {exam_type_id}",
            )
    else:
        exam_ids = [se.id for se in scheme.exams]
        if exam_ids:
            await db.execute(
                delete(SchemeComponent).where(SchemeComponent.scheme_exam_id.in_(exam_ids))
            )
        await db.flush()
        components_to_insert = list(data.components)

    for c in components_to_insert:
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

    sid = scheme.id
    await db.commit()
    db.expire_all()
    return _detail_to_response(await _load_scheme_detail(db, sid))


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

    if data.overwrite:
        await db.execute(
            delete(SchemeComponent).where(SchemeComponent.scheme_exam_id == tgt_exam.id)
        )
        await db.flush()
        existing_keys: set[tuple[int, str]] = set()
    else:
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

    sid = scheme.id
    await db.commit()
    db.expire_all()
    return _detail_to_response(await _load_scheme_detail(db, sid))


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
    for se in scheme.exams:
        if se.grade_scale is not None:
            _validate_grade_scale(se.grade_scale, se.grade_scale.name, errors)
            if se.grade_scale.basis != "PERCENT":
                errors.append(
                    f"Exam grading scale '{se.grade_scale.name}' must be PERCENT-based."
                )
    for ss in scheme.subjects:
        if ss.grade_scale is not None:
            _validate_grade_scale(ss.grade_scale, ss.grade_scale.name, errors)

    exam_ids = {e.id for e in scheme.exams}
    exam_by_id = {e.id: e for e in scheme.exams}
    direct_exams = [e for e in scheme.exams if e.kind == "DIRECT"]
    derived_exams = [e for e in scheme.exams if e.kind == "DERIVED"]
    subj_by_id = {ss.subject_id: ss for ss in scheme.subjects}
    all_exam_types = list((await db.scalars(select(ExamType))).all())
    et_map = {et.id: et for et in all_exam_types}

    final_exams = [e for e in scheme.exams if e.is_final]
    if len(final_exams) == 0:
        errors.append("No final result exam is selected. Choose a final result option in Step 3.")
    elif len(final_exams) > 1:
        errors.append("More than one exam is marked as final; exactly one final exam is required.")
    else:
        final_se = final_exams[0]
        final_et = et_map.get(final_se.exam_type_id)
        if final_et and is_unit_exam_type(final_et.name, final_et.category):
            errors.append("Unit test exams cannot be the final result exam.")
        if final_se.kind == "DERIVED":
            for src in final_se.sources:
                src_se = exam_by_id.get(src.source_exam_id)
                src_et = et_map.get(src_se.exam_type_id) if src_se else None
                if src_et and is_unit_exam_type(src_et.name, src_et.category):
                    errors.append("Unit test exams cannot be part of the final result.")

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
    valid_group_ids = {sg.id for sg in getattr(scheme, "subject_groups", []) or []}
    for ss in scheme.subjects:
        sname = ss.subject.subject_name if ss.subject else f"Subject {ss.subject_id}"
        if ss.group_id is not None and ss.group_id not in valid_group_ids:
            errors.append(f"Subject '{sname}' references an unknown subject group ({ss.group_id}).")
        if ss.kind == "GRADE_ONLY":
            if ss.grade_scale_id is None:
                errors.append(
                    f"Grade-only subject '{sname}' must have a grading scale selected."
                )
            if ss.counts_in_total:
                errors.append(
                    f"Grade-only subject '{sname}' cannot count in the grand total."
                )
        if ss.kind == "SCORED":
            has_parts = any(
                any(c.subject_id == ss.subject_id for c in de.components)
                for de in direct_exams
            )
            if direct_exams and not has_parts:
                errors.append(f"Scored subject '{sname}' has no parts configured in any direct exam.")
            elif direct_exams and has_parts:
                for de in direct_exams:
                    de_et = et_map.get(de.exam_type_id)
                    if de_et is None or is_unit_exam_type(de_et.name, de_et.category):
                        continue
                    has_in_exam = any(c.subject_id == ss.subject_id for c in de.components)
                    if not has_in_exam:
                        warnings.append(
                            f"Subject '{sname}' has no parts configured in '{de_et.name}'."
                        )

    for sg in getattr(scheme, "subject_groups", []) or []:
        members = [ss for ss in scheme.subjects if ss.group_id == sg.id]
        if len(members) < 2:
            errors.append(
                f"Subject group '{sg.name_en}' ({sg.code}) must have at least 2 member subjects."
            )
        if sg.pass_marks is not None and sg.pass_marks < Decimal("0"):
            errors.append(f"Subject group '{sg.name_en}' pass marks cannot be negative.")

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
            if getattr(de, "show_pass_fail", True) and ss and ss.pass_marks is not None:
                if ss.pass_marks < Decimal("0"):
                    errors.append(f"Subject '{sname}' pass marks cannot be negative.")
                elif comp_sum > 0 and ss.pass_marks > comp_sum:
                    errors.append(
                        f"Subject '{sname}' pass marks ({ss.pass_marks}) exceed row total ({comp_sum}) in exam {de.exam_type_id}."
                    )
            if comp_sum > 0 and comp_sum % Decimal("5") != 0:
                warnings.append(
                    f"Subject '{sname}' has an unusual total ({comp_sum}) in exam {de.exam_type_id}."
                )

        # Validate that alternate-slot subjects share the same configured row total
        slot_groups: dict[str, list[tuple[SchemeSubject, Decimal]]] = {}
        for ss in scheme.subjects:
            if not ss.counts_in_total or not ss.slot_code or not ss.slot_code.strip():
                continue
            slot_key = ss.slot_code.strip().upper()
            slot_groups.setdefault(slot_key, []).append(
                (ss, totals_by_subj.get(ss.subject_id, Decimal("0")))
            )
        for slot_key, entries in slot_groups.items():
            if len(entries) < 2:
                continue
            distinct_totals = {tot for _, tot in entries}
            if len(distinct_totals) > 1:
                summary = ", ".join(
                    f"{(ss.subject.subject_name if ss.subject else ss.subject_id)}={tot}"
                    for ss, tot in entries
                )
                errors.append(
                    f"Alternate group '{slot_key}' subjects must have the same row total "
                    f"in exam {de.exam_type_id} ({summary})."
                )

        if getattr(de, "show_pass_fail", True):
            for sg in getattr(scheme, "subject_groups", []) or []:
                if sg.pass_marks is None:
                    continue
                members = [ss for ss in scheme.subjects if ss.group_id == sg.id]
                if not members:
                    continue
                grp_max = sum((totals_by_subj.get(m.subject_id, Decimal("0")) for m in members), Decimal("0"))
                if grp_max > 0 and sg.pass_marks > grp_max:
                    errors.append(
                        f"Subject group '{sg.name_en}' pass marks ({sg.pass_marks}) exceed member max total ({grp_max}) in exam {de.exam_type_id}."
                    )

    # Warn if a SCORED subject has its own PERCENT table that differs from the rulebook overall table
    for ss in scheme.subjects:
        if (
            ss.kind == "SCORED"
            and ss.grade_scale_id
            and ss.grade_scale is not None
            and ss.grade_scale.basis == "PERCENT"
            and ss.grade_scale_id != scheme.overall_scale_id
        ):
            sname = ss.subject.subject_name if ss.subject else f"Subject {ss.subject_id}"
            warnings.append(
                f"Scored subject '{sname}' uses its own percent grade table ('{ss.grade_scale.name}') "
                f"that differs from the rulebook table (probably unintended)."
            )

    # Warn if a subject uses its own MARKS-based scale and its max marks differ across exams showing subject grades
    for ss in scheme.subjects:
        if not ss.grade_scale_id or ss.grade_scale is None or ss.grade_scale.basis != "MARKS":
            continue
        exam_totals: list[tuple[str, Decimal]] = []
        for de in direct_exams:
            if not getattr(de, "show_pass_fail", True):
                continue
            tot = sum(
                (c.max_marks for c in de.components if c.subject_id == ss.subject_id and c.include_in_total),
                Decimal("0"),
            )
            if tot > Decimal("0"):
                de_et = et_map.get(de.exam_type_id)
                ex_name = de_et.name if de_et else f"Exam {de.exam_type_id}"
                exam_totals.append((ex_name, tot))
        if len({tot for _, tot in exam_totals}) > 1:
            sname = ss.subject.subject_name if ss.subject else f"Subject {ss.subject_id}"
            summary = ", ".join(f"{ex_name}={tot}" for ex_name, tot in exam_totals)
            warnings.append(
                f"Subject '{sname}' uses a marks-based grade table ('{ss.grade_scale.name}') "
                f"but its max marks differ across exams ({summary})."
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
    invalidate_active_scheme_cache(db)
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
            pass_marks=ss.pass_marks,
            counts_in_pass=ss.counts_in_pass,
            show_grade=ss.show_grade,
            grade_scale=ss.grade_scale or ex_cfg.grade_scale or cfg.overall_scale,
            rounding_mode=ss.rounding_mode,
            decimal_places=ss.decimal_places,
            absent_fails_subject=ss.absent_fails_subject,
            evaluate_pass_fail=bool(ex_cfg.show_pass_fail),
            group_id=ss.group_id,
            display_order=ss.display_order,
        )

    # Resolve alternate slots in test calculator (pick the slot subject with entered marks,
    # or the first candidate in that slot so slot subjects are counted once).
    def _has_entered_marks(ss_item: SubjectConfig) -> bool:
        if target_exam.kind == "DERIVED":
            for src in target_exam.sources:
                src_ex = exam_by_id.get(src.source_exam_id)
                if src_ex and data.marks.get(src_ex.exam_type_id, {}).get(ss_item.subject_id):
                    return True
            return False
        return bool(data.marks.get(target_exam.exam_type_id, {}).get(ss_item.subject_id))

    selected_for_slot: dict[str, int] = {}
    for ss_item in cfg.subjects:
        if not ss_item.slot_code:
            continue
        sk = ss_item.slot_code.strip().upper()
        if sk not in selected_for_slot or _has_entered_marks(ss_item):
            selected_for_slot.setdefault(sk, ss_item.subject_id)
            if _has_entered_marks(ss_item):
                selected_for_slot[sk] = ss_item.subject_id

    subj_results: list[SubjectResult] = []
    subj_results_for_overall: list[SubjectResult] = []
    sr_by_subj: dict[int, SubjectResult] = {}
    source_srs_by_subj: dict[int, list[tuple]] = {}
    grouped_member_ids = {mid for g in cfg.subject_groups for mid in g.member_subject_ids}

    for ss in cfg.subjects:
        if ss.slot_code and selected_for_slot.get(ss.slot_code.strip().upper()) != ss.subject_id:
            continue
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
            source_srs_by_subj[ss.subject_id] = source_srs
            sr = compute_derived_subject(
                source_srs,
                target_exam,
                ss,
                missing_source_policy=cfg.missing_source_policy,
            )
            subj_results.append(sr)
            sr_by_subj[ss.subject_id] = sr
            if ss.subject_id not in grouped_member_ids:
                subj_results_for_overall.append(sr)
        else:
            s_cfg = _subj_cfg_for_exam(ss, target_exam)
            if not s_cfg.components:
                continue
            ex_marks = data.marks.get(target_exam.exam_type_id, {}).get(ss.subject_id, {})
            parts = {
                code: ComponentMarkInput(p.marks_obtained, p.mark_status)
                for code, p in ex_marks.items()
            }
            sr = compute_subject(parts, s_cfg)
            subj_results.append(sr)
            sr_by_subj[ss.subject_id] = sr
            if ss.subject_id not in grouped_member_ids:
                subj_results_for_overall.append(sr)

    overall_scale_for_exam = target_exam.grade_scale or cfg.overall_scale
    group_outputs: list[dict] = []
    for g in cfg.subject_groups:
        mids = [mid for mid in g.member_subject_ids if mid in sr_by_subj or mid in source_srs_by_subj]
        if not mids:
            continue
        if target_exam.kind == "DERIVED":
            group_source_srs = []
            for src_idx, src in enumerate(target_exam.sources):
                src_member_srs = [
                    sr_src
                    for mid in mids
                    if mid in source_srs_by_subj and src_idx < len(source_srs_by_subj[mid])
                    for _, sr_src in [source_srs_by_subj[mid][src_idx]]
                    if sr_src is not None
                ]
                if src_member_srs:
                    src_grp_sr = compute_subject_group(
                        src_member_srs,
                        g,
                        evaluate_pass_fail=bool(target_exam.show_pass_fail),
                        overall_scale=overall_scale_for_exam,
                    )
                    group_source_srs.append((src, src_grp_sr))
                else:
                    group_source_srs.append((src, None))
            group_subj_cfg = SubjectConfig(
                subject_id=-g.group_id,
                subject_name=g.name_en,
                kind="SCORED",
                counts_in_total=g.counts_in_total,
                counts_in_pass=g.counts_in_pass,
                pass_percentage=g.pass_percentage,
                pass_marks=g.pass_marks,
                grade_scale=g.grade_scale or overall_scale_for_exam,
                rounding_mode=g.rounding_mode,
                decimal_places=g.decimal_places,
                evaluate_pass_fail=bool(target_exam.show_pass_fail),
                display_order=g.display_order,
            )
            grp_sr = compute_derived_subject(
                group_source_srs,
                target_exam,
                group_subj_cfg,
                missing_source_policy=cfg.missing_source_policy,
            )
        else:
            member_srs = [sr_by_subj[mid] for mid in mids if mid in sr_by_subj]
            grp_sr = compute_subject_group(
                member_srs,
                g,
                evaluate_pass_fail=bool(target_exam.show_pass_fail),
                overall_scale=overall_scale_for_exam,
            )
        subj_results_for_overall.append(grp_sr)
        group_outputs.append(
            {
                "group_id": g.group_id,
                "code": g.code,
                "name_en": g.name_en,
                "name_mr": g.name_mr,
                "marks_obtained": float(grp_sr.marks_obtained) if grp_sr.marks_obtained is not None else None,
                "total_marks": float(grp_sr.total_marks),
                "percentage": float(grp_sr.percentage) if grp_sr.percentage is not None else None,
                "grade": grp_sr.grade,
                "remark": grp_sr.remark,
                "status": grp_sr.status,
            }
        )

    overall = compute_exam_overall(
        subj_results_for_overall,
        ExamOverallConfig(
            grade_scale=overall_scale_for_exam,
            rounding_mode=cfg.rounding_mode,
            decimal_places=cfg.percent_decimals,
            show_pass_fail=bool(target_exam.show_pass_fail),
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
        "groups": group_outputs,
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
                        "kind": comp.subject_configs[s.id].kind if s.id in comp.subject_configs else "SCORED",
                        "group_id": comp.subject_configs[s.id].group_id if s.id in comp.subject_configs else None,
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
                "group_results": {
                    str(g.group_id): {
                        "group_id": g.group_id,
                        "code": g.code,
                        "name_en": g.name_en,
                        "name_mr": g.name_mr,
                        "marks_obtained": (
                            float(comp.group_results[(student.id, g.group_id)].marks_obtained)
                            if comp.group_results[(student.id, g.group_id)].marks_obtained is not None
                            else None
                        ),
                        "total_marks": float(comp.group_results[(student.id, g.group_id)].total_marks),
                        "percentage": (
                            float(comp.group_results[(student.id, g.group_id)].percentage)
                            if comp.group_results[(student.id, g.group_id)].percentage is not None
                            else None
                        ),
                        "grade": comp.group_results[(student.id, g.group_id)].grade,
                        "status": comp.group_results[(student.id, g.group_id)].status,
                    }
                    for g in comp.groups
                    if (student.id, g.group_id) in comp.group_results
                },
            }
        )
    return {
        "scheme_id": scheme.id,
        "status": scheme.status,
        "show_pass_fail": comp.show_pass_fail,
        "groups": [
            {
                "group_id": g.group_id,
                "code": g.code,
                "name_en": g.name_en,
                "name_mr": g.name_mr,
                "counts_in_total": g.counts_in_total,
                "counts_in_pass": g.counts_in_pass,
                "pass_marks": float(g.pass_marks) if g.pass_marks is not None else None,
                "member_subject_ids": list(g.member_subject_ids),
            }
            for g in comp.groups
        ],
        "students": students_out,
    }