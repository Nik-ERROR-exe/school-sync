import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal
from sqlalchemy import delete, func, or_
from sqlalchemy.orm import joinedload, selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.result import Result
from app.models.student import Student
from app.models.school_class import SchoolClass, class_subjects
from app.models.subject import Subject
from app.models.exam_type import ExamType
from app.models.teacher_class_subject import TeacherClassSubject
from app.models.subject_exam_component import SubjectExamComponent
from app.models.result_component import ResultComponent
from app.models.result_scheme import (
    GradingScale,
    ResultScheme,
    SchemeExam,
    SchemeSubject,
    StudentSubjectEnrollment,
)
from app.schemas.result import ResultCreate, ResultCreateWithComponents
from app.schemas.result_component import ResultCellPatchRequest

from app.core.date_utils import get_current_academic_year
from app.core.exceptions import ResourceNotFoundException, ValidationException, ForbiddenException
from app.services.result_engine import (
    ComponentConfig,
    ComponentMarkInput,
    ExamConfig,
    ExamOverallConfig,
    ExamOverallResult,
    ExamSourceConfig,
    RankConfig,
    RoundingMode,
    SchemeConfig,
    StudentOverallEntry,
    SubjectConfig,
    SubjectGroupConfig,
    SubjectResult,
    compute_component_subset_subject,
    compute_derived_subject,
    compute_exam_overall,
    compute_rank,
    compute_subject,
    compute_subject_group,
    resolve_student_subjects,
    to_decimal,
)
from app.services.result_engine.grading import GradingScaleConfig
from app.services.result_engine.scheme_loader import (
    _get_engine_cache,
    _to_scheme_config,
    load_active_scheme,
    subject_code_sort_key,
)
from typing import Iterable, List, Optional, Sequence
from datetime import datetime

logger = logging.getLogger("uvicorn.error")


def _academic_year_filter(acad_year: str):
    """Filter Result rows by academic_year; NULL rows fall back to '2026-27'."""
    if acad_year == "2026-27":
        return or_(Result.academic_year == acad_year, Result.academic_year.is_(None))
    return Result.academic_year == acad_year


def roll_no_sort_key(roll_no: Optional[str], fallback_id: int = 0) -> tuple[int, int, str, int]:
    """Sort numeric roll numbers numerically, and non-numeric roll numbers safely after."""
    raw = (roll_no or "").strip()
    if raw.isdigit():
        return (0, int(raw), "", fallback_id)
    return (1, 0, raw.lower(), fallback_id)


@dataclass
class ClassExamComputation:
    school_class: Optional[SchoolClass]
    subjects: list[Subject]
    subject_configs: dict[int, SubjectConfig]
    students: list[Student]
    results_lookup: dict[tuple[int, int], Result]
    components_lookup: dict[int, dict[str, Decimal]]
    subject_results: dict[tuple[int, int], SubjectResult]
    overall_results: dict[int, ExamOverallResult]
    ranks: dict[int, Optional[int]]
    component_statuses_lookup: dict[int, dict[str, str]] = field(default_factory=dict)
    show_pass_fail: bool = True
    groups: list[SubjectGroupConfig] = field(default_factory=list)
    group_results: dict[tuple[int, int], SubjectResult] = field(default_factory=dict)
    read_only: bool = False
    is_derived: bool = False
    alias_of: Optional[dict] = None
    not_configured_message: Optional[str] = None
    source_exam_labels: list[str] = field(default_factory=list)
    derived_subject_details: dict[tuple[int, int], dict] = field(default_factory=dict)
    derived_group_details: dict[tuple[int, int], dict] = field(default_factory=dict)
    partial_source_students: set[int] = field(default_factory=set)


def _is_annual_exam_type(et: Optional[ExamType]) -> bool:
    if et is None:
        return False
    name = (et.name or "").strip().lower()
    cat = (getattr(et, "category", None) or "").strip().upper()
    return cat == "ANNUAL" or name in ("annual", "annual exam", "final", "final exam")


def _short_source_label(name: str, idx: int) -> str:
    low = (name or "").strip().lower()
    if "semester 1" in low or low in ("sem 1", "sem i", "term 1"):
        return "Sem I"
    if "semester 2" in low or low in ("sem 2", "sem ii", "term 2"):
        return "Sem II"
    return name or f"Exam {idx + 1}"


@dataclass(frozen=True)
class ResolvedExamComponent:
    component_code: str
    display_label: str
    max_marks: Decimal
    is_required: bool
    display_order: int
    counted_max: Optional[Decimal] = None
    pass_min: Optional[Decimal] = None
    include_in_total: bool = True
    include_in_pass: bool = True

    @property
    def code(self) -> str:
        return self.component_code

    @property
    def order(self) -> int:
        return self.display_order


def _build_subject_config(
    subject_id: int,
    subject_name: str,
    components: Sequence[ResolvedExamComponent | SubjectExamComponent],
    scheme_subject: Optional[SubjectConfig] = None,
    scheme: Optional[SchemeConfig] = None,
    evaluate_pass_fail: bool = True,
    exam_grade_scale: Optional[GradingScaleConfig] = None,
) -> SubjectConfig:
    comp_tuple = tuple(
        ComponentConfig(
            component_code=c.component_code,
            max_marks=to_decimal(c.max_marks),
            display_label=c.display_label,
            display_order=c.display_order,
            counted_max=getattr(c, "counted_max", None),
            pass_min=getattr(c, "pass_min", None),
            include_in_total=bool(getattr(c, "include_in_total", True)),
            include_in_pass=bool(getattr(c, "include_in_pass", True)),
            is_required=bool(getattr(c, "is_required", True)),
        )
        for c in sorted(components, key=lambda x: (x.display_order, getattr(x, "id", 0), x.component_code))
    )
    if scheme_subject is not None:
        return SubjectConfig(
            subject_id=subject_id,
            subject_name=subject_name or scheme_subject.subject_name,
            components=comp_tuple or scheme_subject.components,
            kind=scheme_subject.kind,
            slot_code=scheme_subject.slot_code,
            counts_in_total=scheme_subject.counts_in_total,
            max_marks=scheme_subject.max_marks,
            pass_percentage=scheme_subject.pass_percentage,
            pass_marks=scheme_subject.pass_marks,
            counts_in_pass=scheme_subject.counts_in_pass,
            show_grade=scheme_subject.show_grade,
            grade_scale=(
                scheme_subject.grade_scale
                if scheme_subject.grade_scale is not None
                else (exam_grade_scale or (scheme.overall_scale if scheme else None))
            ),
            rounding_mode=scheme_subject.rounding_mode,
            decimal_places=scheme_subject.decimal_places,
            absent_fails_subject=scheme_subject.absent_fails_subject,
            evaluate_pass_fail=evaluate_pass_fail,
            group_id=scheme_subject.group_id,
            display_order=scheme_subject.display_order,
        )
    return SubjectConfig(
        subject_id=subject_id,
        subject_name=subject_name,
        components=comp_tuple,
        pass_percentage=scheme.pass_percent if scheme else None,
        grade_scale=exam_grade_scale or (scheme.overall_scale if scheme else None),
        rounding_mode=scheme.rounding_mode if scheme else RoundingMode.HALF_UP,
        decimal_places=scheme.percent_decimals if scheme else 2,
        evaluate_pass_fail=evaluate_pass_fail,
    )


async def resolve_exam_components_batch(
    db: AsyncSession,
    class_names: Iterable[str],
    academic_year: str,
    subject_ids: Iterable[int],
    exam_type_ids: Iterable[int],
) -> tuple[dict[tuple[str, int, int], list[ResolvedExamComponent]], dict[str, Optional[SchemeConfig]]]:
    """Resolve exam parts in bulk for (class_name, subject_id, exam_type_id).

    Uses the ACTIVE ResultScheme's scheme_components when an ACTIVE rulebook with
    configured exams exists for (class_name, academic_year). Only falls back to the
    legacy subject_exam_components table when no ACTIVE rulebook exists.
    """
    class_set = {c for c in class_names if c}
    subj_set = {s for s in subject_ids if s is not None}
    exam_set = {e for e in exam_type_ids if e is not None}
    if not class_set:
        return {}, {}

    req_cache: dict[tuple[str, str], Optional[SchemeConfig]] = db.info.setdefault(
        "_result_scheme_cache", {}
    )
    eng_cache = _get_engine_cache(db)
    missing_classes: list[str] = []
    for c_name in class_set:
        key = (c_name, academic_year)
        if key in req_cache:
            continue
        if eng_cache is not None and key in eng_cache:
            req_cache[key] = eng_cache[key]
            continue
        missing_classes.append(c_name)

    if missing_classes:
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
                ResultScheme.class_name.in_(missing_classes),
                ResultScheme.academic_year == academic_year,
                ResultScheme.status == "ACTIVE",
            )
        )
        loaded_schemes = list((await db.scalars(stmt)).unique().all())
        loaded_by_class = {s.class_name: _to_scheme_config(s) for s in loaded_schemes}
        for c_name in missing_classes:
            cfg = loaded_by_class.get(c_name)
            req_cache[(c_name, academic_year)] = cfg
            if eng_cache is not None and cfg is not None:
                eng_cache[(c_name, academic_year)] = cfg

    scheme_by_class = {c: req_cache.get((c, academic_year)) for c in class_set}
    components_by_key: dict[tuple[str, int, int], list[ResolvedExamComponent]] = {}
    fallback_classes: set[str] = set()

    for c_name in class_set:
        sc = scheme_by_class.get(c_name)
        if sc is None or not sc.exams:
            fallback_classes.add(c_name)
            continue
        exam_by_type = {ex.exam_type_id: ex for ex in sc.exams}
        for ex_id in exam_set:
            ex_cfg = exam_by_type.get(ex_id)
            if ex_cfg is None:
                continue
            for subj_id in subj_set:
                comps = ex_cfg.components_by_subject.get(subj_id)
                if not comps:
                    continue
                components_by_key[(c_name, subj_id, ex_id)] = [
                    ResolvedExamComponent(
                        component_code=c.component_code,
                        display_label=c.display_label or c.component_code,
                        max_marks=c.max_marks,
                        is_required=c.is_required,
                        display_order=c.display_order,
                        counted_max=c.counted_max,
                        pass_min=c.pass_min,
                        include_in_total=c.include_in_total,
                        include_in_pass=c.include_in_pass,
                    )
                    for c in sorted(comps, key=lambda x: (x.display_order, x.component_code))
                ]

    if fallback_classes and subj_set and exam_set:
        legacy_stmt = (
            select(SubjectExamComponent)
            .where(
                SubjectExamComponent.class_name.in_(fallback_classes),
                SubjectExamComponent.subject_id.in_(subj_set),
                SubjectExamComponent.exam_type_id.in_(exam_set),
            )
            .order_by(SubjectExamComponent.display_order, SubjectExamComponent.id)
        )
        legacy_rows = list((await db.scalars(legacy_stmt)).all())
        for row in legacy_rows:
            components_by_key.setdefault(
                (row.class_name, row.subject_id, row.exam_type_id), []
            ).append(
                ResolvedExamComponent(
                    component_code=row.component_code,
                    display_label=row.display_label,
                    max_marks=to_decimal(row.max_marks),
                    is_required=True,
                    display_order=row.display_order,
                )
            )

    return components_by_key, scheme_by_class


async def resolve_exam_components(
    db: AsyncSession,
    class_name: str,
    academic_year: str,
    subject_id: int,
    exam_type_id: int,
) -> list[ResolvedExamComponent]:
    """Return configured parts for (class_name, academic_year, subject_id, exam_type_id)
    from the ACTIVE rulebook, falling back to legacy subject_exam_components only when
    no ACTIVE rulebook exists."""
    by_key, _ = await resolve_exam_components_batch(
        db,
        [class_name],
        academic_year,
        [subject_id],
        [exam_type_id],
    )
    return by_key.get((class_name, subject_id, exam_type_id), [])


def _extract_part_inputs(r: Optional[Result]) -> dict[str, ComponentMarkInput]:
    if r is None:
        return {}
    return {
        rc.component_code: ComponentMarkInput(
            marks_obtained=rc.marks_obtained,
            mark_status=getattr(rc, "mark_status", "ENTERED") or "ENTERED",
        )
        for rc in (r.components or [])
    }


async def compute_class_exam_results(
    db: AsyncSession,
    class_id: int,
    exam_type_id: int,
    academic_year: Optional[str] = None,
    scheme_override: Optional[SchemeConfig] = None,
) -> ClassExamComputation:
    """Load class, active ResultScheme (if any), subjects/components, and marks from DB,
    then delegate all subject, derived-exam, overall, and rank calculations to result_engine.
    """
    t0 = time.perf_counter()
    school_class = (
        (
            await db.scalars(
                select(SchoolClass)
                .options(joinedload(SchoolClass.subjects))
                .where(SchoolClass.id == class_id)
            )
        )
        .unique()
        .first()
    )
    if school_class is None:
        return ClassExamComputation(
            school_class=None,
            subjects=[],
            subject_configs={},
            students=[],
            results_lookup={},
            components_lookup={},
            subject_results={},
            overall_results={},
            ranks={},
        )

    acad_year = academic_year or get_current_academic_year()
    scheme = (
        scheme_override
        if scheme_override is not None
        else await load_active_scheme(db, school_class.class_name, acad_year)
    )
    scheme_subj_by_id: dict[int, SubjectConfig] = (
        {ss.subject_id: ss for ss in scheme.subjects} if scheme else {}
    )
    scheme_order_by_id: dict[int, int] = (
        {ss.subject_id: idx for idx, ss in enumerate(scheme.subjects)} if scheme else {}
    )

    et_rows = list((await db.scalars(select(ExamType))).all())
    et_by_id = {e.id: e for e in et_rows}
    req_exam_type = et_by_id.get(exam_type_id)

    effective_exam_type_id = exam_type_id
    alias_of: Optional[dict] = None
    read_only = False

    scheme_exam: Optional[ExamConfig] = None
    scheme_exam_by_id: dict[int, ExamConfig] = {}
    if scheme:
        scheme_exam_by_id = {e.scheme_exam_id: e for e in scheme.exams}
        for e in scheme.exams:
            if e.exam_type_id == exam_type_id:
                scheme_exam = e
                break

    # Handle Annual exam: Std 1-8 aliases to final DIRECT exam (Semester 2); unconfigured returns notice
    if _is_annual_exam_type(req_exam_type):
        if scheme is None:
            return ClassExamComputation(
                school_class=school_class,
                subjects=[],
                subject_configs={},
                students=[],
                results_lookup={},
                components_lookup={},
                subject_results={},
                overall_results={},
                ranks={},
                read_only=True,
                not_configured_message="Annual result is not configured for this standard",
            )
        if scheme_exam is None:
            final_direct = next(
                (e for e in scheme.exams if e.is_final and e.kind == "DIRECT"),
                None,
            )
            if final_direct is not None:
                final_et = et_by_id.get(final_direct.exam_type_id)
                effective_exam_type_id = final_direct.exam_type_id
                scheme_exam = final_direct
                read_only = True
                alias_of = {
                    "exam_type_id": final_direct.exam_type_id,
                    "exam_name": final_et.name if final_et else f"Exam {final_direct.exam_type_id}",
                }
            else:
                return ClassExamComputation(
                    school_class=school_class,
                    subjects=[],
                    subject_configs={},
                    students=[],
                    results_lookup={},
                    components_lookup={},
                    subject_results={},
                    overall_results={},
                    ranks={},
                    read_only=True,
                    not_configured_message="Annual result is not configured for this standard",
                )
        elif scheme_exam.kind == "DERIVED":
            read_only = True

    subjects = list(school_class.subjects or [])
    subject_map = {s.id: s for s in subjects}

    # Determine which exam_type_ids we need to load Result rows for
    needed_exam_type_ids = {effective_exam_type_id}
    if scheme_exam and scheme_exam.kind == "DERIVED":
        needed_exam_type_ids = {
            src.source_exam_type_id
            for src in scheme_exam.sources
            if src.source_exam_type_id
        }

    # Determine students to load (SECTION vs STANDARD rank scope) in ONE query
    rank_scope = scheme.rank_scope if scheme else "SECTION"
    if rank_scope == "STANDARD":
        peer_class_subq = select(SchoolClass.id).where(
            SchoolClass.class_name == school_class.class_name
        )
        all_scope_students = list(
            (
                await db.scalars(
                    select(Student).where(Student.class_id.in_(peer_class_subq))
                )
            ).all()
        )
        peer_class_ids = sorted({s.class_id for s in all_scope_students}) or [class_id]
    else:
        peer_class_ids = [class_id]
        all_scope_students = list(
            (await db.scalars(select(Student).where(Student.class_id == class_id))).all()
        )

    all_scope_students.sort(key=lambda s: roll_no_sort_key(s.roll_no, s.id))
    section_students = [s for s in all_scope_students if s.class_id == class_id]

    all_student_ids = [s.id for s in all_scope_students]
    results: list[Result] = []
    if all_student_ids and needed_exam_type_ids:
        results = list(
            (
                await db.scalars(
                    select(Result)
                    .options(joinedload(Result.components))
                    .where(
                        Result.student_id.in_(all_student_ids),
                        Result.exam_type_id.in_(needed_exam_type_ids),
                        _academic_year_filter(acad_year),
                    )
                )
            )
            .unique()
            .all()
        )

    # Include any subjects present in results that are not in class_subjects
    missing_subj_ids = {r.subject_id for r in results if r.subject_id not in subject_map}
    if missing_subj_ids:
        extra_subjs = list(
            (await db.scalars(select(Subject).where(Subject.id.in_(missing_subj_ids)))).all()
        )
        for es in extra_subjs:
            subjects.append(es)
            subject_map[es.id] = es

    # Order subjects by rulebook order (display_order, then id); fallback to main-first code order
    if scheme:
        subjects.sort(
            key=lambda s: (
                1 if (scheme_subj_by_id.get(s.id) and scheme_subj_by_id[s.id].kind == "GRADE_ONLY") else 0,
                scheme_order_by_id.get(s.id, 999999),
                subject_code_sort_key(
                    s.code,
                    s.id,
                    scheme_subj_by_id[s.id].kind if s.id in scheme_subj_by_id else None,
                ),
                s.id,
            )
        )
    else:
        subjects.sort(key=lambda s: (subject_code_sort_key(s.code, s.id), s.id))

    # Load SubjectExamComponent fallback ONLY when no ACTIVE rulebook (with exams) exists
    smm_by_exam_subj: dict[tuple[int, int], list[SubjectExamComponent]] = {}
    if (scheme is None or not scheme.exams) and needed_exam_type_ids:
        smm_records = list(
            (
                await db.scalars(
                    select(SubjectExamComponent).where(
                        SubjectExamComponent.class_name == school_class.class_name,
                        SubjectExamComponent.exam_type_id.in_(needed_exam_type_ids),
                    )
                )
            ).all()
        )
        for c in smm_records:
            smm_by_exam_subj.setdefault((c.exam_type_id, c.subject_id), []).append(c)

    def _subject_cfg_for_exam(subj: Subject, ex_id: int, ex_cfg: Optional[ExamConfig]) -> SubjectConfig:
        ss = scheme_subj_by_id.get(subj.id)
        ex_show_pf = bool(ex_cfg.show_pass_fail) if ex_cfg is not None else True
        if ex_cfg and subj.id in ex_cfg.components_by_subject:
            comp_tuple = ex_cfg.components_by_subject[subj.id]
            return SubjectConfig(
                subject_id=subj.id,
                subject_name=subj.subject_name,
                components=comp_tuple,
                kind=ss.kind if ss else "SCORED",
                slot_code=ss.slot_code if ss else None,
                counts_in_total=ss.counts_in_total if ss else True,
                max_marks=ss.max_marks if ss else None,
                pass_percentage=(
                    ss.pass_percentage
                    if ss and ss.pass_percentage is not None
                    else (scheme.pass_percent if scheme else None)
                ),
                pass_marks=ss.pass_marks if ss else None,
                counts_in_pass=ss.counts_in_pass if ss else True,
                show_grade=ss.show_grade if ss else True,
                grade_scale=(
                    ss.grade_scale
                    if ss and ss.grade_scale is not None
                    else (
                        ex_cfg.grade_scale
                        if ex_cfg and ex_cfg.grade_scale is not None
                        else (scheme.overall_scale if scheme else None)
                    )
                ),
                rounding_mode=scheme.rounding_mode if scheme else RoundingMode.HALF_UP,
                decimal_places=scheme.percent_decimals if scheme else 2,
                absent_fails_subject=ss.absent_fails_subject if ss else True,
                evaluate_pass_fail=ex_show_pf,
                group_id=ss.group_id if ss else None,
                display_order=ss.display_order if ss else 0,
            )
        return _build_subject_config(
            subj.id,
            subj.subject_name,
            smm_by_exam_subj.get((ex_id, subj.id), []),
            scheme_subject=ss,
            scheme=scheme,
            evaluate_pass_fail=ex_show_pf,
            exam_grade_scale=ex_cfg.grade_scale if ex_cfg else None,
        )

    is_derived = bool(scheme_exam and scheme_exam.kind == "DERIVED")
    is_subset = bool(is_derived and scheme_exam and scheme_exam.method == "COMPONENT_SUBSET")
    exam_show_pass_fail = bool(scheme_exam.show_pass_fail) if scheme_exam is not None else True
    subject_configs: dict[int, SubjectConfig] = {
        s.id: _subject_cfg_for_exam(s, effective_exam_type_id, scheme_exam) for s in subjects
    }

    results_by_key = {(r.student_id, r.subject_id, r.exam_type_id): r for r in results}
    results_lookup = {
        (r.student_id, r.subject_id): r
        for r in results
        if r.exam_type_id == effective_exam_type_id and r.student_id in {s.id for s in section_students}
    }
    components_lookup: dict[int, dict[str, Decimal]] = {}
    component_statuses_lookup: dict[int, dict[str, str]] = {}
    for r in results_lookup.values():
        components_lookup[r.id] = {
            rc.component_code: to_decimal(rc.marks_obtained)
            for rc in (r.components or [])
            if rc.marks_obtained is not None
        }
        component_statuses_lookup[r.id] = {
            rc.component_code: (rc.mark_status or "ENTERED")
            for rc in (r.components or [])
        }

    overall_cfg = ExamOverallConfig(
        grade_scale=(
            scheme_exam.grade_scale
            if scheme_exam and scheme_exam.grade_scale is not None
            else (scheme.overall_scale if scheme else None)
        ),
        rounding_mode=scheme.rounding_mode if scheme else RoundingMode.HALF_UP,
        decimal_places=scheme.percent_decimals if scheme else 2,
        show_pass_fail=exam_show_pass_fail,
    )
    rank_cfg = RankConfig(
        rank_scope=rank_scope,
        rank_basis=scheme.rank_basis if scheme else "PERCENT",
        rank_include_failed=scheme.rank_include_failed if scheme else True,
    )

    # Load enrollments and per-division subjects for slot resolution
    enrollments_by_student: dict[int, set[int]] = {}
    div_subjects_by_class: dict[int, set[int]] = {}
    has_slots = bool(scheme and any(ss.slot_code for ss in scheme.subjects))
    if has_slots and all_student_ids:
        enr_rows = (
            await db.execute(
                select(
                    StudentSubjectEnrollment.student_id,
                    StudentSubjectEnrollment.subject_id,
                ).where(
                    StudentSubjectEnrollment.student_id.in_(all_student_ids),
                    StudentSubjectEnrollment.academic_year == acad_year,
                )
            )
        ).all()
        for sid, subid in enr_rows:
            enrollments_by_student.setdefault(sid, set()).add(subid)
        cs_rows = (
            await db.execute(
                select(class_subjects.c.class_id, class_subjects.c.subject_id).where(
                    class_subjects.c.class_id.in_(peer_class_ids)
                )
            )
        ).all()
        for cid, subid in cs_rows:
            div_subjects_by_class.setdefault(cid, set()).add(subid)

    subject_results: dict[tuple[int, int], SubjectResult] = {}
    overall_results_all: dict[int, ExamOverallResult] = {}
    rank_entries: list[StudentOverallEntry] = []

    allowed_subject_ids = (
        set(scheme_exam.subject_filter)
        if scheme_exam and scheme_exam.subject_filter is not None
        else None
    )

    source_exam_labels: list[str] = []
    if is_derived and not is_subset and scheme_exam is not None:
        for idx, src in enumerate(scheme_exam.sources):
            src_ex = scheme_exam_by_id.get(src.source_exam_id)
            src_et_id = src_ex.exam_type_id if src_ex else src.source_exam_type_id
            src_et = et_by_id.get(src_et_id)
            source_exam_labels.append(
                _short_source_label(src_et.name if src_et else f"Exam {idx + 1}", idx)
            )

    if is_derived and scheme_exam is not None:
        configured_subjects = [
            s
            for s in subjects
            if (allowed_subject_ids is None or s.id in allowed_subject_ids)
            and any(
                subj_id_has_cfg
                for src in scheme_exam.sources
                for src_ex in [scheme_exam_by_id.get(src.source_exam_id)]
                for subj_id_has_cfg in [
                    (src_ex is not None and s.id in src_ex.components_by_subject)
                    or bool(smm_by_exam_subj.get((src.source_exam_id if src_ex is None else src_ex.exam_type_id, s.id)))
                ]
            )
        ]
    else:
        configured_subjects = [
            s
            for s in subjects
            if (allowed_subject_ids is None or s.id in allowed_subject_ids)
            and subject_configs[s.id].components
        ]

    configured_id_set = {s.id for s in configured_subjects}
    # Ignore subjects with no parts in this exam ONLY when the exam has at least one
    # configured subject; unconfigured exams keep all subjects and show "Not configured".
    active_subjects = (
        configured_subjects
        if (scheme_exam is not None and len(configured_subjects) > 0)
        else subjects
    )

    active_subj_pos = {s.id: idx for idx, s in enumerate(active_subjects)}
    active_subj_id_set = set(active_subj_pos.keys())
    active_groups: list[tuple[SubjectGroupConfig, list[int]]] = []
    if scheme and scheme.subject_groups:
        for g in scheme.subject_groups:
            mids = [mid for mid in g.member_subject_ids if mid in active_subj_id_set]
            if mids:
                mids.sort(key=lambda mid: active_subj_pos[mid])
                active_groups.append((g, mids))
        active_groups.sort(
            key=lambda item: (min(active_subj_pos[m] for m in item[1]), item[0].group_id)
        )
    grouped_member_ids = {mid for _, mids in active_groups for mid in mids}
    group_results: dict[tuple[int, int], SubjectResult] = {}
    derived_subject_details: dict[tuple[int, int], dict] = {}
    derived_group_details: dict[tuple[int, int], dict] = {}
    partial_source_students: set[int] = set()

    for student in all_scope_students:
        slot_reason: Optional[str] = None
        student_allowed_ids = configured_id_set
        if has_slots and scheme is not None:
            resolved_cfgs, slot_reason = resolve_student_subjects(
                [ss for ss in scheme.subjects if ss.subject_id in configured_id_set],
                enrolled_subject_ids=enrollments_by_student.get(student.id),
                division_subject_ids=div_subjects_by_class.get(student.class_id, set()),
            )
            student_allowed_ids = {c.subject_id for c in resolved_cfgs}

        stu_subj_results_for_overall: list[SubjectResult] = []
        stu_sr_by_subj: dict[int, SubjectResult] = {}
        source_srs_by_subj: dict[int, list[tuple[ExamSourceConfig, Optional[SubjectResult]]]] = {}
        for subj in active_subjects:
            if is_subset and scheme_exam is not None and scheme_exam.sources:
                src = scheme_exam.sources[0]
                src_ex = scheme_exam_by_id.get(src.source_exam_id)
                src_ex_type_id = src_ex.exam_type_id if src_ex else src.source_exam_type_id
                src_cfg = _subject_cfg_for_exam(subj, src_ex_type_id, src_ex)
                r = results_by_key.get((student.id, subj.id, src_ex_type_id))
                sr = compute_component_subset_subject(
                    _extract_part_inputs(r),
                    src_cfg.components,
                    scheme_exam,
                    subject_configs[subj.id],
                )
            elif is_derived and scheme_exam is not None:
                source_srs = []
                for src in scheme_exam.sources:
                    src_ex = scheme_exam_by_id.get(src.source_exam_id)
                    src_ex_type_id = src_ex.exam_type_id if src_ex else src.source_exam_type_id
                    src_cfg = _subject_cfg_for_exam(subj, src_ex_type_id, src_ex)
                    if not src_cfg.components:
                        source_srs.append((src, None))
                        continue
                    r = results_by_key.get((student.id, subj.id, src_ex_type_id))
                    sr_src = compute_subject(_extract_part_inputs(r), src_cfg) if r else None
                    source_srs.append((src, sr_src))

                source_srs_by_subj[subj.id] = source_srs
                sr = compute_derived_subject(
                    source_srs,
                    scheme_exam,
                    subject_configs[subj.id],
                    missing_source_policy=scheme.missing_source_policy if scheme else "USE_AVAILABLE",
                )
                if student.class_id == class_id and not is_subset:
                    src_vals = [
                        float(sr_src.marks_obtained)
                        if (sr_src is not None and sr_src.status != "INCOMPLETE" and sr_src.marks_obtained is not None)
                        else None
                        for _, sr_src in source_srs
                    ]
                    avail_vals = [v for v in src_vals if v is not None]
                    total_sum = sum(avail_vals) if avail_vals else None
                    derived_subject_details[(student.id, subj.id)] = {
                        "sources": src_vals,
                        "total": total_sum,
                    }
                    if (
                        subj.id in student_allowed_ids
                        and subj.id not in grouped_member_ids
                        and len(src_vals) > 1
                        and 0 < len(avail_vals) < len(src_vals)
                    ):
                        partial_source_students.add(student.id)
            else:
                cfg = subject_configs[subj.id]
                r = results_by_key.get((student.id, subj.id, effective_exam_type_id))
                sr = compute_subject(_extract_part_inputs(r), cfg)

            stu_sr_by_subj[subj.id] = sr
            if student.class_id == class_id:
                subject_results[(student.id, subj.id)] = sr
            if subj.id in student_allowed_ids and subj.id not in grouped_member_ids:
                stu_subj_results_for_overall.append(sr)

        for g, mids in active_groups:
            student_mids = [mid for mid in mids if mid in student_allowed_ids]
            if not student_mids:
                continue
            if is_derived and not is_subset and scheme_exam is not None:
                group_source_srs: list[tuple[ExamSourceConfig, Optional[SubjectResult]]] = []
                for src_idx, src in enumerate(scheme_exam.sources):
                    src_member_srs = [
                        sr_src
                        for mid in student_mids
                        if mid in source_srs_by_subj and src_idx < len(source_srs_by_subj[mid])
                        for _, sr_src in [source_srs_by_subj[mid][src_idx]]
                        if sr_src is not None
                    ]
                    if src_member_srs:
                        src_grp_sr = compute_subject_group(
                            src_member_srs,
                            g,
                            evaluate_pass_fail=exam_show_pass_fail,
                            overall_scale=overall_cfg.grade_scale,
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
                    grade_scale=g.grade_scale or overall_cfg.grade_scale,
                    rounding_mode=g.rounding_mode,
                    decimal_places=g.decimal_places,
                    evaluate_pass_fail=exam_show_pass_fail,
                    display_order=g.display_order,
                )
                grp_sr = compute_derived_subject(
                    group_source_srs,
                    scheme_exam,
                    group_subj_cfg,
                    missing_source_policy=scheme.missing_source_policy if scheme else "USE_AVAILABLE",
                )
                if student.class_id == class_id:
                    src_vals = [
                        float(sr_src.marks_obtained)
                        if (sr_src is not None and sr_src.status != "INCOMPLETE" and sr_src.marks_obtained is not None)
                        else None
                        for _, sr_src in group_source_srs
                    ]
                    avail_vals = [v for v in src_vals if v is not None]
                    total_sum = sum(avail_vals) if avail_vals else None
                    derived_group_details[(student.id, g.group_id)] = {
                        "sources": src_vals,
                        "total": total_sum,
                    }
                    if len(src_vals) > 1 and 0 < len(avail_vals) < len(src_vals):
                        partial_source_students.add(student.id)
            else:
                member_srs = [stu_sr_by_subj[mid] for mid in student_mids if mid in stu_sr_by_subj]
                grp_sr = compute_subject_group(
                    member_srs,
                    g,
                    evaluate_pass_fail=exam_show_pass_fail,
                    overall_scale=overall_cfg.grade_scale,
                )
            if student.class_id == class_id:
                group_results[(student.id, g.group_id)] = grp_sr
            stu_subj_results_for_overall.append(grp_sr)

        overall = compute_exam_overall(stu_subj_results_for_overall, overall_cfg)
        if slot_reason is not None:
            overall = ExamOverallResult(
                total_obtained=overall.total_obtained,
                total_max=overall.total_max,
                percentage=overall.percentage,
                exact_percentage=overall.exact_percentage,
                grade=None,
                result_status=None if not exam_show_pass_fail else "INCOMPLETE",
                remark=None,
                incomplete_reason=slot_reason,
            )
        overall_results_all[student.id] = overall
        rank_entries.append(
            StudentOverallEntry(
                student_id=student.id,
                overall=overall,
                section_id=student.class_id,
            )
        )

    all_ranks = compute_rank(rank_entries, rank_cfg)
    section_ids = {s.id for s in section_students}
    overall_results = {sid: ov for sid, ov in overall_results_all.items() if sid in section_ids}
    ranks = {sid: rk for sid, rk in all_ranks.items() if sid in section_ids}

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    logger.info(
        "compute_class_exam_results class=%s exam=%s students=%d subjects=%d elapsed_ms=%.1f",
        class_id,
        exam_type_id,
        len(section_students),
        len(subjects),
        elapsed_ms,
    )

    return ClassExamComputation(
        school_class=school_class,
        subjects=active_subjects,
        subject_configs=subject_configs,
        students=section_students,
        results_lookup=results_lookup,
        components_lookup=components_lookup,
        component_statuses_lookup=component_statuses_lookup,
        subject_results=subject_results,
        overall_results=overall_results,
        ranks=ranks,
        show_pass_fail=exam_show_pass_fail,
        groups=[g for g, _ in active_groups],
        group_results=group_results,
        read_only=read_only,
        is_derived=(is_derived and not is_subset),
        alias_of=alias_of,
        source_exam_labels=source_exam_labels,
        derived_subject_details=derived_subject_details,
        derived_group_details=derived_group_details,
        partial_source_students=partial_source_students,
    )


def build_class_results_layout(
    comp: ClassExamComputation,
    subject_ids_filter: Optional[set[int]] = None,
) -> tuple[dict, dict[int, dict[str, Any]]]:
    """Build the canonical table layout and flattened cell map shared by UI and Excel export."""
    if comp.not_configured_message:
        return {
            "read_only": True,
            "is_derived": False,
            "alias_of": None,
            "not_configured_message": comp.not_configured_message,
            "show_rank": False,
            "show_result": False,
            "show_remark": False,
            "column_groups": [],
        }, {}

    subjects = [
        s for s in comp.subjects
        if subject_ids_filter is None or s.id in subject_ids_filter
    ]
    scored_subjects = [s for s in subjects if comp.subject_configs[s.id].kind != "GRADE_ONLY"]
    grade_only_subjects = [s for s in subjects if comp.subject_configs[s.id].kind == "GRADE_ONLY"]
    group_by_id = {g.group_id: g for g in comp.groups}

    column_groups: list[dict] = []
    seen_groups: set[int] = set()

    if comp.is_derived:
        src_labels = comp.source_exam_labels or ["Sem I", "Sem II"]

        def _derived_sub_cols(prefix: str, include_grade: bool = False) -> list[dict]:
            cols = [
                {
                    "key": f"{prefix}:src_{idx}",
                    "label": lbl,
                    "is_editable": False,
                    "is_summary": False,
                }
                for idx, lbl in enumerate(src_labels)
            ]
            cols.append({
                "key": f"{prefix}:total",
                "label": "Total",
                "is_editable": False,
                "is_summary": False,
            })
            cols.append({
                "key": f"{prefix}:avg",
                "label": "Average",
                "is_editable": False,
                "is_summary": True,
            })
            if include_grade:
                cols.append({
                    "key": f"{prefix}:grade",
                    "label": "Grade",
                    "is_editable": False,
                    "is_summary": True,
                })
            return cols

        for s in scored_subjects:
            gid = comp.subject_configs[s.id].group_id
            if gid is not None and gid in group_by_id and subject_ids_filter is None:
                if gid in seen_groups:
                    continue
                seen_groups.add(gid)
                grp = group_by_id[gid]
                column_groups.append({
                    "id": f"grp_{gid}",
                    "title": grp.name_en,
                    "kind": "group",
                    "group_id": gid,
                    "sub_columns": _derived_sub_cols(f"grp_{gid}", include_grade=False),
                })
            else:
                column_groups.append({
                    "id": f"subj_{s.id}",
                    "title": s.subject_name,
                    "kind": "subject",
                    "subject_id": s.id,
                    "sub_columns": _derived_sub_cols(f"subj_{s.id}", include_grade=False),
                })

        column_groups.append({
            "id": "overall",
            "title": "Overall",
            "kind": "overall",
            "sub_columns": [
                {"key": "overall:total", "label": "Grand Total", "is_editable": False, "is_summary": True},
                {"key": "overall:percentage", "label": "%", "is_editable": False, "is_summary": True},
                {"key": "overall:grade", "label": "Grade", "is_editable": False, "is_summary": True},
                {"key": "overall:remark", "label": "Remark", "is_editable": False, "is_summary": True},
                {"key": "overall:rank", "label": "Rank", "is_editable": False, "is_summary": True},
            ],
        })

        for s in grade_only_subjects:
            column_groups.append({
                "id": f"go_{s.id}",
                "title": s.subject_name,
                "kind": "grade_only",
                "subject_id": s.id,
                "sub_columns": _derived_sub_cols(f"subj_{s.id}", include_grade=True),
            })

        cells_by_student: dict[int, dict[str, Any]] = {}
        for stu in comp.students:
            row_cells: dict[str, Any] = {}
            for s in scored_subjects:
                gid = comp.subject_configs[s.id].group_id
                if gid is not None and gid in group_by_id and subject_ids_filter is None:
                    detail = comp.derived_group_details.get((stu.id, gid), {})
                    grp_sr = comp.group_results.get((stu.id, gid))
                    src_vals = detail.get("sources") or [None] * len(src_labels)
                    for idx in range(len(src_labels)):
                        row_cells[f"grp_{gid}:src_{idx}"] = src_vals[idx] if idx < len(src_vals) else None
                    row_cells[f"grp_{gid}:total"] = detail.get("total")
                    row_cells[f"grp_{gid}:avg"] = (
                        float(grp_sr.marks_obtained)
                        if (grp_sr is not None and grp_sr.marks_obtained is not None)
                        else None
                    )
                else:
                    detail = comp.derived_subject_details.get((stu.id, s.id), {})
                    sr = comp.subject_results.get((stu.id, s.id))
                    src_vals = detail.get("sources") or [None] * len(src_labels)
                    for idx in range(len(src_labels)):
                        row_cells[f"subj_{s.id}:src_{idx}"] = src_vals[idx] if idx < len(src_vals) else None
                    row_cells[f"subj_{s.id}:total"] = detail.get("total")
                    row_cells[f"subj_{s.id}:avg"] = (
                        float(sr.marks_obtained)
                        if (sr is not None and sr.marks_obtained is not None)
                        else None
                    )

            ov = comp.overall_results[stu.id]
            has_any = ov.total_obtained is not None
            row_cells["overall:total"] = float(ov.total_obtained) if has_any and ov.total_obtained is not None else None
            row_cells["overall:percentage"] = float(ov.percentage) if has_any and ov.percentage is not None else None
            row_cells["overall:grade"] = ov.grade if has_any else None
            row_cells["overall:remark"] = ov.remark if has_any else None
            row_cells["overall:rank"] = comp.ranks.get(stu.id)

            for s in grade_only_subjects:
                detail = comp.derived_subject_details.get((stu.id, s.id), {})
                sr = comp.subject_results.get((stu.id, s.id))
                src_vals = detail.get("sources") or [None] * len(src_labels)
                for idx in range(len(src_labels)):
                    row_cells[f"subj_{s.id}:src_{idx}"] = src_vals[idx] if idx < len(src_vals) else None
                row_cells[f"subj_{s.id}:total"] = detail.get("total")
                row_cells[f"subj_{s.id}:avg"] = (
                    float(sr.marks_obtained)
                    if (sr is not None and sr.marks_obtained is not None)
                    else None
                )
                row_cells[f"subj_{s.id}:grade"] = sr.grade if sr is not None else None

            cells_by_student[stu.id] = row_cells

        return {
            "read_only": True,
            "is_derived": True,
            "alias_of": None,
            "not_configured_message": None,
            "show_rank": True,
            "show_result": False,
            "show_remark": True,
            "column_groups": column_groups,
        }, cells_by_student

    # DIRECT (or alias_of DIRECT) layout
    for s in scored_subjects:
        cfg = comp.subject_configs[s.id]
        gid = cfg.group_id
        if gid is not None and gid in group_by_id and subject_ids_filter is None:
            if gid in seen_groups:
                continue
            seen_groups.add(gid)
            grp = group_by_id[gid]
            members = [m for m in scored_subjects if comp.subject_configs[m.id].group_id == gid]
            member_cols = []
            for m in members:
                m_cfg = comp.subject_configs[m.id]
                m_subs = [
                    {
                        "key": f"subj_{m.id}:comp_{c.component_code}",
                        "label": c.display_label,
                        "max_marks": float(c.max_marks),
                        "is_editable": not comp.read_only,
                        "is_summary": False,
                    }
                    for c in m_cfg.components
                ]
                m_subs.append({
                    "key": f"subj_{m.id}:subtotal",
                    "label": "एकूण",
                    "is_editable": False,
                    "is_summary": True,
                })
                member_cols.append({
                    "id": f"subj_{m.id}",
                    "title": m.subject_name,
                    "subject_id": m.id,
                    "sub_columns": m_subs,
                })
            grp_summary_cols = [
                {"key": f"grp_{gid}:total", "label": "Total", "is_editable": False, "is_summary": True},
            ]
            column_groups.append({
                "id": f"grp_{gid}",
                "title": grp.name_en,
                "kind": "group",
                "group_id": gid,
                "members": member_cols,
                "summary_columns": grp_summary_cols,
                "sub_columns": [sc for mc in member_cols for sc in mc["sub_columns"]] + grp_summary_cols,
            })
        else:
            s_subs = [
                {
                    "key": f"subj_{s.id}:comp_{c.component_code}",
                    "label": c.display_label,
                    "max_marks": float(c.max_marks),
                    "is_editable": not comp.read_only,
                    "is_summary": False,
                }
                for c in cfg.components
            ]
            s_subs.append({
                "key": f"subj_{s.id}:subtotal",
                "label": "एकूण",
                "is_editable": False,
                "is_summary": True,
            })
            if comp.show_pass_fail and cfg.show_grade:
                s_subs.append({
                    "key": f"subj_{s.id}:grade",
                    "label": "Grade",
                    "is_editable": False,
                    "is_summary": True,
                })
            column_groups.append({
                "id": f"subj_{s.id}",
                "title": s.subject_name,
                "kind": "subject",
                "subject_id": s.id,
                "sub_columns": s_subs,
            })

    overall_subs = [
        {"key": "overall:total", "label": "Total", "is_editable": False, "is_summary": True},
        {"key": "overall:percentage", "label": "%", "is_editable": False, "is_summary": True},
        {"key": "overall:grade", "label": "Grade", "is_editable": False, "is_summary": True},
    ]
    if comp.show_pass_fail:
        overall_subs.append(
            {"key": "overall:result", "label": "Result", "is_editable": False, "is_summary": True}
        )
    column_groups.append({
        "id": "overall",
        "title": "Overall",
        "kind": "overall",
        "sub_columns": overall_subs,
    })

    for s in grade_only_subjects:
        cfg = comp.subject_configs[s.id]
        go_subs = [
            {
                "key": f"subj_{s.id}:comp_{c.component_code}",
                "label": c.display_label if len(cfg.components) > 1 else "Mark",
                "max_marks": float(c.max_marks),
                "is_editable": not comp.read_only,
                "is_summary": False,
            }
            for c in cfg.components
        ]
        if not go_subs:
            go_subs.append({
                "key": f"subj_{s.id}:subtotal",
                "label": "Mark",
                "is_editable": False,
                "is_summary": False,
            })
        if comp.show_pass_fail:
            go_subs.append({
                "key": f"subj_{s.id}:grade",
                "label": "Grade",
                "is_editable": False,
                "is_summary": True,
            })
        column_groups.append({
            "id": f"go_{s.id}",
            "title": s.subject_name,
            "kind": "grade_only",
            "subject_id": s.id,
            "sub_columns": go_subs,
        })

    cells_by_student = {}
    for stu in comp.students:
        row_cells = {}
        for s in subjects:
            cfg = comp.subject_configs[s.id]
            r = comp.results_lookup.get((stu.id, s.id))
            sr = comp.subject_results[(stu.id, s.id)]
            comps = comp.components_lookup.get(r.id, {}) if r else {}
            statuses = comp.component_statuses_lookup.get(r.id, {}) if r else {}
            for c in cfg.components:
                st = statuses.get(c.component_code, "ENTERED")
                if st == "ABSENT":
                    row_cells[f"subj_{s.id}:comp_{c.component_code}"] = "AB"
                elif st == "EXEMPT":
                    row_cells[f"subj_{s.id}:comp_{c.component_code}"] = "EX"
                else:
                    row_cells[f"subj_{s.id}:comp_{c.component_code}"] = (
                        float(comps[c.component_code]) if c.component_code in comps else None
                    )
            row_cells[f"subj_{s.id}:subtotal"] = (
                float(sr.marks_obtained) if sr.marks_obtained is not None else None
            )
            row_cells[f"subj_{s.id}:grade"] = sr.grade
        for g in comp.groups:
            grp_sr = comp.group_results.get((stu.id, g.group_id))
            if grp_sr is not None:
                row_cells[f"grp_{g.group_id}:total"] = (
                    float(grp_sr.marks_obtained) if grp_sr.marks_obtained is not None else None
                )
                row_cells[f"grp_{g.group_id}:grade"] = grp_sr.grade
                row_cells[f"grp_{g.group_id}:result"] = grp_sr.status
        ov = comp.overall_results[stu.id]
        has_any = ov.total_obtained is not None
        row_cells["overall:total"] = float(ov.total_obtained) if has_any and ov.total_obtained is not None else None
        row_cells["overall:percentage"] = float(ov.percentage) if has_any and ov.percentage is not None else None
        row_cells["overall:grade"] = ov.grade if has_any else None
        row_cells["overall:result"] = ov.result_status if has_any else None
        row_cells["overall:rank"] = comp.ranks.get(stu.id)
        cells_by_student[stu.id] = row_cells

    return {
        "read_only": comp.read_only,
        "is_derived": False,
        "alias_of": comp.alias_of,
        "not_configured_message": None,
        "show_rank": True,
        "show_result": comp.show_pass_fail,
        "show_remark": False,
        "column_groups": column_groups,
    }, cells_by_student


async def calculate_class_overall_results(db: AsyncSession, class_id: int, exam_type_id: int) -> dict:
    """Compute overall totals, percentage, grade, result_status, and rank for every student in a class."""
    comp = await compute_class_exam_results(db, class_id, exam_type_id)
    if not comp.students:
        return {}

    overall_summary = {}
    for student in comp.students:
        ov = comp.overall_results[student.id]
        has_results = ov.total_obtained is not None
        overall_summary[student.id] = {
            "total_obtained": float(ov.total_obtained) if ov.total_obtained is not None else 0.0,
            "total_max": float(ov.total_max),
            "percentage": float(ov.percentage) if ov.percentage is not None else 0.0,
            "grade": ov.grade,
            "rank": comp.ranks.get(student.id),
            "has_results": has_results,
            "result_status": ov.result_status,
        }
    return overall_summary


async def _check_teacher_authorized(
    db: AsyncSession,
    results_data: List[ResultCreate],
    student_ids: set,
    teacher_id: int,
) -> None:
    """Raise ForbiddenException unless the teacher teaches every (class, subject)
    referenced by the batch. Authority comes from the explicit
    teacher_class_subjects mapping."""
    authorized_pairs = set(
        (await db.execute(
            select(TeacherClassSubject.class_id, TeacherClassSubject.subject_id).where(
                TeacherClassSubject.teacher_id == teacher_id
            )
        )).all()
    )

    student_class_map = dict(
        (await db.execute(
            select(Student.id, Student.class_id).where(Student.id.in_(student_ids))
        )).all()
    )

    unauthorized = []
    for data in results_data:
        student_class_id = student_class_map.get(data.student_id)
        if (student_class_id, data.subject_id) not in authorized_pairs:
            unauthorized.append((data.student_id, data.subject_id))
    if unauthorized:
        raise ForbiddenException(
            "You are not assigned to teach one or more of the requested "
            f"student/subject pairs: {unauthorized}. You may only enter marks "
            "for subjects you teach in your own classes."
        )


async def get_subject_components(
    db: AsyncSession,
    class_name: str,
    subject_id: int,
    exam_type_id: int,
) -> list[ResolvedExamComponent]:
    return await resolve_exam_components(
        db,
        class_name,
        get_current_academic_year(),
        subject_id,
        exam_type_id,
    )


_VALID_MARK_STATUSES = {"ENTERED", "ABSENT", "EXEMPT", "NOT_ENTERED"}


def _validate_and_compute_components(
    *,
    class_name: Optional[str],
    subject_id: int,
    exam_type_id: int,
    config_components: Sequence[ResolvedExamComponent],
    raw_entries: Sequence[tuple[str, Optional[float], str]],
    active_scheme: Optional[SchemeConfig],
) -> tuple[SubjectResult, list[tuple[str, Optional[float], str]]]:
    if not config_components:
        raise ValidationException(
            f"No components configured for class '{class_name}', "
            f"subject ID {subject_id}, exam type ID "
            f"{exam_type_id}. Configure them first."
        )

    config_by_code = {c.component_code: c for c in config_components}
    provided_map: dict[str, tuple[Optional[float], str]] = {}
    for code, marks_val, m_status in raw_entries:
        provided_map[code] = (marks_val, m_status or "ENTERED")

    for code in provided_map:
        if code not in config_by_code:
            raise ValidationException(
                f"Component '{code}' is not configured for class "
                f"'{class_name}', subject {subject_id}, exam "
                f"{exam_type_id}."
            )

    normalized: list[tuple[str, Optional[float], str]] = []
    parts_input: dict[str, ComponentMarkInput] = {}
    for code, (marks_val, m_status) in provided_map.items():
        if m_status not in _VALID_MARK_STATUSES:
            raise ValidationException(
                f"Component '{code}' has invalid mark_status '{m_status}'."
            )
        if m_status == "ENTERED":
            if marks_val is None:
                raise ValidationException(
                    f"Component '{code}' marks_obtained is required when mark_status is ENTERED."
                )
            marks_dec = to_decimal(marks_val)
            if marks_dec < 0:
                raise ValidationException(
                    f"Component '{code}' marks_obtained ({marks_val}) cannot be negative."
                )
            component_max = to_decimal(config_by_code[code].max_marks)
            if marks_dec > component_max:
                raise ValidationException(
                    f"Component '{code}' marks_obtained "
                    f"({marks_val}) exceeds configured max_marks "
                    f"({component_max}) for class '{class_name}', subject "
                    f"{subject_id}, exam {exam_type_id}."
                )
            normalized.append((code, marks_val, m_status))
            parts_input[code] = ComponentMarkInput(marks_obtained=marks_dec, mark_status=m_status)
        else:
            normalized.append((code, None, m_status))
            parts_input[code] = ComponentMarkInput(marks_obtained=None, mark_status=m_status)

    ss_cfg = (
        next((s for s in active_scheme.subjects if s.subject_id == subject_id), None)
        if active_scheme
        else None
    )
    ex_show_pf = (
        next(
            (bool(ex.show_pass_fail) for ex in active_scheme.exams if ex.exam_type_id == exam_type_id),
            True,
        )
        if active_scheme
        else True
    )
    subj_cfg = _build_subject_config(
        subject_id,
        "",
        config_components,
        scheme_subject=ss_cfg,
        scheme=active_scheme,
        evaluate_pass_fail=ex_show_pf,
    )
    sr = compute_subject(parts_input, subj_cfg)
    return sr, normalized


async def create_result_batch_with_components(
    db: AsyncSession,
    results_data: list[ResultCreateWithComponents],
    teacher_id: int,
    is_admin: bool = False,
) -> list[Result]:
    """
    Component-aware replacement for create_result_batch. Stages the
    same authorization and approval rules as the old function but
    writes ResultComponent rows instead of the three fixed component
    columns. Still writes denormalized marks_obtained/total_marks/
    percentage/grade to the Result row for backward compatibility.
    """
    if not results_data:
        return []

    # 1. Bulk validate existence of Students, Subjects, and ExamTypes
    student_ids = {d.student_id for d in results_data}
    subject_ids = {d.subject_id for d in results_data}
    exam_type_ids = {d.exam_type_id for d in results_data}

    found_student_ids = set((await db.scalars(select(Student.id).where(Student.id.in_(student_ids)))).all())
    missing_students = student_ids - found_student_ids
    if missing_students:
        raise ResourceNotFoundException("Student", str(next(iter(missing_students))))

    found_subject_ids = set((await db.scalars(select(Subject.id).where(Subject.id.in_(subject_ids)))).all())
    missing_subjects = subject_ids - found_subject_ids
    if missing_subjects:
        raise ResourceNotFoundException("Subject", str(next(iter(missing_subjects))))

    found_exam_type_ids = set((await db.scalars(select(ExamType.id).where(ExamType.id.in_(exam_type_ids)))).all())
    missing_exam_types = exam_type_ids - found_exam_type_ids
    if missing_exam_types:
        raise ResourceNotFoundException("ExamType", str(next(iter(missing_exam_types))))

    # 2. Authorization check
    if not is_admin:
        await _check_teacher_authorized(db, results_data, student_ids, teacher_id)

    # 3. Students with school_class to build student_id -> class_name map
    students = (await db.scalars(
        select(Student)
        .options(joinedload(Student.school_class))
        .where(Student.id.in_(student_ids))
    )).all()
    student_class_name_map = {
        s.id: s.school_class.class_name for s in students if s.school_class
    }

    # 4. Existing results for the batch (scoped to academic year)
    acad_year = get_current_academic_year()
    existing_results = (await db.scalars(
        select(Result).where(
            Result.student_id.in_(student_ids),
            Result.subject_id.in_(subject_ids),
            Result.exam_type_id.in_(exam_type_ids),
            _academic_year_filter(acad_year),
        )
    )).all()
    existing_map = {(r.student_id, r.subject_id, r.exam_type_id): r for r in existing_results}

    # 5. Resolve all needed parts in bulk (ACTIVE rulebook first, legacy fallback only if none)
    class_names = {c for c in student_class_name_map.values() if c}
    components_by_key, schemes_by_class = await resolve_exam_components_batch(
        db,
        class_names,
        acad_year,
        subject_ids,
        exam_type_ids,
    )

    # 6. Validate + persist
    results = []
    now = datetime.utcnow()
    for d in results_data:
        c_name = student_class_name_map.get(d.student_id)
        key = (c_name, d.subject_id, d.exam_type_id)
        config_components = components_by_key.get(key, [])
        active_scheme = schemes_by_class.get(c_name) if c_name else None

        raw_entries = [
            (
                c.component_code,
                c.marks_obtained,
                getattr(c, "mark_status", "ENTERED") or "ENTERED",
            )
            for c in d.components
        ]
        sr, normalized_entries = _validate_and_compute_components(
            class_name=c_name,
            subject_id=d.subject_id,
            exam_type_id=d.exam_type_id,
            config_components=config_components,
            raw_entries=raw_entries,
            active_scheme=active_scheme,
        )
        marks_obtained = sr.marks_obtained if sr.marks_obtained is not None else Decimal("0")
        total_marks = sr.total_marks
        percentage = sr.percentage
        grade = sr.grade

        rkey = (d.student_id, d.subject_id, d.exam_type_id)
        existing = existing_map.get(rkey)

        if existing:
            if not is_admin and existing.status == "approved":
                raise ForbiddenException(
                    "Cannot overwrite an already approved result (student "
                    f"{d.student_id}, subject {d.subject_id}). Contact the "
                    "administrator to amend it."
                )
            existing.marks_obtained = marks_obtained
            existing.total_marks = total_marks
            existing.percentage = percentage
            existing.grade = grade
            existing.status = "submitted"
            existing.submitted_by_id = teacher_id
            existing.submitted_at = now
            existing.scheme_id = active_scheme.id if active_scheme else existing.scheme_id
            existing.academic_year = acad_year
            existing.result_status = sr.status
            existing.computed_at = now
            await db.execute(
                delete(ResultComponent).where(ResultComponent.result_id == existing.id)
            )
            target_result = existing
        else:
            target_result = Result(
                student_id=d.student_id,
                subject_id=d.subject_id,
                exam_type_id=d.exam_type_id,
                marks_obtained=marks_obtained,
                total_marks=total_marks,
                percentage=percentage,
                grade=grade,
                status="submitted",
                submitted_by_id=teacher_id,
                submitted_at=now,
                scheme_id=active_scheme.id if active_scheme else None,
                academic_year=acad_year,
                result_status=sr.status,
                computed_at=now,
            )
            db.add(target_result)
            await db.flush()

        for code, marks_val, m_status in normalized_entries:
            db.add(ResultComponent(
                result_id=target_result.id,
                component_code=code,
                marks_obtained=marks_val,
                mark_status=m_status,
            ))

        results.append(target_result)

    await db.commit()

    # 7. Reload with joined relationships
    result_ids = [r.id for r in results]
    final_results = (await db.scalars(
        select(Result).options(
            joinedload(Result.student).joinedload(Student.school_class),
            joinedload(Result.subject),
            joinedload(Result.exam_type),
            joinedload(Result.components),
        ).where(Result.id.in_(result_ids))
    )).unique().all()

    return list(final_results)


async def update_result_with_components(
    db: AsyncSession,
    result_id: int,
    data: dict,
) -> Result:
    """
    Component-aware replacement for update_result. Requires the components
    key; any other update shape is rejected.
    """
    if "components" not in data:
        raise ValidationException("components is required when updating a result.")

    stmt = (
        select(Result)
        .options(
            joinedload(Result.student).joinedload(Student.school_class),
            joinedload(Result.subject),
            joinedload(Result.exam_type),
            selectinload(Result.components),
        )
        .where(Result.id == result_id)
    )

    res = await db.execute(stmt)
    db_result = res.scalar_one_or_none()
    if not db_result:
        raise ResourceNotFoundException("Result", str(result_id))

    class_name = db_result.student.school_class.class_name if db_result.student and db_result.student.school_class else None
    if not class_name:
        raise ValidationException("Student class not found for max marks lookup")

    acad_year = db_result.academic_year or get_current_academic_year()
    config_components = await resolve_exam_components(
        db, class_name, acad_year, db_result.subject_id, db_result.exam_type_id
    )
    active_scheme = await load_active_scheme(db, class_name, acad_year)
    raw_entries = [
        (
            c["component_code"],
            c.get("marks_obtained"),
            c.get("mark_status") or "ENTERED",
        )
        for c in data["components"]
    ]
    # Validate ONLY the sent entries first
    _validate_and_compute_components(
        class_name=class_name,
        subject_id=db_result.subject_id,
        exam_type_id=db_result.exam_type_id,
        config_components=config_components,
        raw_entries=raw_entries,
        active_scheme=active_scheme,
    )

    # Merge sent entries into existing stored components (never deleting unsent parts)
    existing_by_code = {rc.component_code: rc for rc in (db_result.components or [])}
    for code, marks_val, m_status in raw_entries:
        m_status_norm = (m_status or "ENTERED").upper()
        if m_status_norm == "ENTERED" and marks_val is None:
            existing_rc = existing_by_code.pop(code, None)
            if existing_rc is not None:
                await db.delete(existing_rc)
        else:
            stored_val = to_decimal(marks_val) if m_status_norm == "ENTERED" else None
            existing_rc = existing_by_code.get(code)
            if existing_rc is not None:
                existing_rc.marks_obtained = stored_val
                existing_rc.mark_status = m_status_norm
            else:
                new_rc = ResultComponent(
                    result_id=db_result.id,
                    component_code=code,
                    marks_obtained=stored_val,
                    mark_status=m_status_norm,
                )
                db.add(new_rc)
                existing_by_code[code] = new_rc

    merged_raw = [
        (
            code,
            float(rc.marks_obtained) if rc.marks_obtained is not None else None,
            rc.mark_status or "ENTERED",
        )
        for code, rc in existing_by_code.items()
    ]
    if merged_raw:
        sr, _ = _validate_and_compute_components(
            class_name=class_name,
            subject_id=db_result.subject_id,
            exam_type_id=db_result.exam_type_id,
            config_components=config_components,
            raw_entries=merged_raw,
            active_scheme=active_scheme,
        )
        marks_obtained = sr.marks_obtained if sr.marks_obtained is not None else Decimal("0")
        total_marks = sr.total_marks
        percentage = sr.percentage
        grade = sr.grade
        subj_status = sr.status
    else:
        marks_obtained = Decimal("0")
        total_marks = sum((to_decimal(c.max_marks) for c in config_components), Decimal("0"))
        percentage = None
        grade = None
        subj_status = "INCOMPLETE"

    db_result.marks_obtained = marks_obtained
    db_result.total_marks = total_marks
    db_result.percentage = percentage
    db_result.grade = grade
    db_result.scheme_id = active_scheme.id if active_scheme else db_result.scheme_id
    db_result.academic_year = acad_year
    db_result.result_status = subj_status
    db_result.computed_at = datetime.utcnow()

    if "status" in data:
        db_result.status = data["status"]

    await db.commit()
    await db.refresh(db_result)
    return db_result


async def _compute_patch_group_result(
    db: AsyncSession,
    active_scheme: Optional[SchemeConfig],
    ss_cfg: Optional[SubjectConfig],
    student_id: int,
    exam_type_id: int,
    acad_year: str,
    patched_subject_id: int,
    patched_sr: SubjectResult,
    evaluate_pass_fail: bool,
) -> Optional[dict]:
    if active_scheme is None or ss_cfg is None or ss_cfg.group_id is None:
        return None
    group_cfg = next(
        (g for g in active_scheme.subject_groups if g.group_id == ss_cfg.group_id),
        None,
    )
    if group_cfg is None:
        return None
    exam_cfg = next(
        (ex for ex in active_scheme.exams if ex.exam_type_id == exam_type_id),
        None,
    )
    member_ids = [
        mid
        for mid in group_cfg.member_subject_ids
        if exam_cfg is None or not exam_cfg.components_by_subject or mid in exam_cfg.components_by_subject
    ]
    if patched_subject_id not in member_ids:
        member_ids.append(patched_subject_id)
    other_ids = [mid for mid in member_ids if mid != patched_subject_id]

    sib_by_subj: dict[int, Result] = {}
    if other_ids:
        sib_rows = list(
            (
                await db.scalars(
                    select(Result)
                    .options(selectinload(Result.components))
                    .where(
                        Result.student_id == student_id,
                        Result.subject_id.in_(other_ids),
                        Result.exam_type_id == exam_type_id,
                        or_(Result.academic_year == acad_year, Result.academic_year.is_(None)),
                    )
                    .order_by(Result.id.desc())
                )
            )
            .unique()
            .all()
        )
        for row in sib_rows:
            if row.subject_id not in sib_by_subj:
                sib_by_subj[row.subject_id] = row

    subj_cfg_by_id = {s.subject_id: s for s in active_scheme.subjects}
    member_srs: list[SubjectResult] = []
    for mid in member_ids:
        if mid == patched_subject_id:
            member_srs.append(patched_sr)
            continue
        mem_ss = subj_cfg_by_id.get(mid)
        comps = exam_cfg.components_by_subject.get(mid, ()) if exam_cfg else ()
        mem_cfg = SubjectConfig(
            subject_id=mid,
            subject_name=mem_ss.subject_name if mem_ss else "",
            components=comps or (mem_ss.components if mem_ss else ()),
            kind=mem_ss.kind if mem_ss else "SCORED",
            slot_code=mem_ss.slot_code if mem_ss else None,
            counts_in_total=mem_ss.counts_in_total if mem_ss else True,
            max_marks=mem_ss.max_marks if mem_ss else None,
            pass_percentage=mem_ss.pass_percentage if mem_ss else active_scheme.pass_percent,
            pass_marks=mem_ss.pass_marks if mem_ss else None,
            counts_in_pass=mem_ss.counts_in_pass if mem_ss else True,
            grade_scale=mem_ss.grade_scale if mem_ss and mem_ss.grade_scale else active_scheme.overall_scale,
            rounding_mode=active_scheme.rounding_mode,
            decimal_places=active_scheme.percent_decimals,
            absent_fails_subject=False,
            evaluate_pass_fail=evaluate_pass_fail,
            group_id=group_cfg.group_id,
            display_order=mem_ss.display_order if mem_ss else 0,
        )
        member_srs.append(compute_subject(_extract_part_inputs(sib_by_subj.get(mid)), mem_cfg))

    grp_overall_scale = (
        exam_cfg.grade_scale
        if exam_cfg and exam_cfg.grade_scale is not None
        else active_scheme.overall_scale
    )
    grp_sr = compute_subject_group(
        member_srs,
        group_cfg,
        evaluate_pass_fail=evaluate_pass_fail,
        overall_scale=grp_overall_scale,
    )
    return {
        "group_id": group_cfg.group_id,
        "code": group_cfg.code,
        "name_en": group_cfg.name_en,
        "name_mr": group_cfg.name_mr,
        "marks_obtained": float(grp_sr.marks_obtained) if grp_sr.marks_obtained is not None else None,
        "total_marks": float(grp_sr.total_marks),
        "percentage": float(grp_sr.percentage) if grp_sr.percentage is not None else None,
        "grade": grp_sr.grade,
        "status": grp_sr.status,
    }


async def patch_result_cell(
    db: AsyncSession,
    data: ResultCellPatchRequest,
    actor_id: int,
    is_admin: bool = False,
) -> dict:
    """Atomically upsert or clear one ResultComponent cell and recompute the subject row."""
    t0 = time.perf_counter()
    bind = db.get_bind()
    is_pg = bind is not None and bind.dialect.name == "postgresql"

    # Acquire PG transaction advisory lock in the same round-trip as fetching Student + SchoolClass
    if is_pg:
        k1 = int(data.student_id) & 0x7FFFFFFF
        k2 = ((int(data.subject_id) * 100003) ^ int(data.exam_type_id)) & 0x7FFFFFFF
        lock_expr = func.pg_advisory_xact_lock(k1, k2)
        stu_row = (
            await db.execute(
                select(Student, SchoolClass, lock_expr)
                .join(SchoolClass, Student.class_id == SchoolClass.id, isouter=True)
                .where(Student.id == data.student_id)
            )
        ).first()
        student = stu_row[0] if stu_row else None
        school_class = stu_row[1] if stu_row else None
    else:
        stu_row = (
            await db.execute(
                select(Student, SchoolClass)
                .join(SchoolClass, Student.class_id == SchoolClass.id, isouter=True)
                .where(Student.id == data.student_id)
            )
        ).first()
        student = stu_row[0] if stu_row else None
        school_class = stu_row[1] if stu_row else None

    if student is None:
        raise ResourceNotFoundException("Student", str(data.student_id))
    if school_class is None:
        raise ValidationException("Student class not found for max marks lookup")

    if not is_admin:
        authorized = (
            await db.execute(
                select(TeacherClassSubject.id)
                .where(
                    TeacherClassSubject.teacher_id == actor_id,
                    TeacherClassSubject.class_id == student.class_id,
                    TeacherClassSubject.subject_id == data.subject_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if authorized is None:
            raise ForbiddenException(
                "You are not assigned to teach this student's class/subject."
            )

    acad_year = (
        data.academic_year.strip()
        if (is_admin and getattr(data, "academic_year", None) and data.academic_year.strip())
        else get_current_academic_year()
    )
    config_components = await resolve_exam_components(
        db, school_class.class_name, acad_year, data.subject_id, data.exam_type_id
    )
    if not config_components:
        raise ValidationException(
            f"No components configured for class '{school_class.class_name}', "
            f"subject ID {data.subject_id}, exam type ID {data.exam_type_id}. Configure them first."
        )

    config_by_code = {c.component_code: c for c in config_components}
    if data.component_code not in config_by_code:
        raise ValidationException(
            f"Component '{data.component_code}' is not configured for class "
            f"'{school_class.class_name}', subject {data.subject_id}, exam {data.exam_type_id}."
        )

    m_status = (data.mark_status or "ENTERED").upper()
    if m_status not in _VALID_MARK_STATUSES:
        raise ValidationException(
            f"Component '{data.component_code}' has invalid mark_status '{m_status}'."
        )

    if m_status == "ENTERED" and data.marks_obtained is not None:
        marks_dec = to_decimal(data.marks_obtained)
        if marks_dec < 0:
            raise ValidationException(
                f"Component '{data.component_code}' marks_obtained ({data.marks_obtained}) cannot be negative."
            )
        comp_max = to_decimal(config_by_code[data.component_code].max_marks)
        if marks_dec > comp_max:
            raise ValidationException(
                f"Component '{data.component_code}' marks_obtained ({data.marks_obtained}) "
                f"exceeds configured max_marks ({comp_max}) for class '{school_class.class_name}', "
                f"subject {data.subject_id}, exam {data.exam_type_id}."
            )
    else:
        marks_dec = None

    active_scheme = await load_active_scheme(db, school_class.class_name, acad_year)
    ss_cfg = (
        next((s for s in active_scheme.subjects if s.subject_id == data.subject_id), None)
        if active_scheme
        else None
    )
    subject_name = ss_cfg.subject_name if ss_cfg and ss_cfg.subject_name else ""
    if not subject_name:
        subj_row = await db.get(Subject, data.subject_id)
        if subj_row is None:
            raise ResourceNotFoundException("Subject", str(data.subject_id))
        subject_name = subj_row.subject_name

    ex_cfg = (
        next(
            (ex for ex in active_scheme.exams if ex.exam_type_id == data.exam_type_id),
            None,
        )
        if active_scheme
        else None
    )
    ex_show_pf = bool(ex_cfg.show_pass_fail) if ex_cfg is not None else True
    subj_cfg = _build_subject_config(
        data.subject_id,
        subject_name,
        config_components,
        scheme_subject=ss_cfg,
        scheme=active_scheme,
        evaluate_pass_fail=ex_show_pf,
        exam_grade_scale=ex_cfg.grade_scale if ex_cfg else None,
    )

    res_stmt = (
        select(Result)
        .options(selectinload(Result.components))
        .where(
            Result.student_id == data.student_id,
            Result.subject_id == data.subject_id,
            Result.exam_type_id == data.exam_type_id,
            _academic_year_filter(acad_year),
        )
        .order_by(Result.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if is_pg:
        res_stmt = res_stmt.with_for_update()

    existing = (await db.scalars(res_stmt)).first()
    if existing and not is_admin and existing.status == "approved":
        raise ForbiddenException(
            "Cannot overwrite an already approved result "
            f"(student {data.student_id}, subject {data.subject_id}). "
            "Contact the administrator to amend it."
        )

    is_clear = m_status == "ENTERED" and data.marks_obtained is None
    if existing is None and is_clear:
        sr_empty = compute_subject({}, subj_cfg)
        group_result = await _compute_patch_group_result(
            db,
            active_scheme,
            ss_cfg,
            data.student_id,
            data.exam_type_id,
            acad_year,
            data.subject_id,
            sr_empty,
            ex_show_pf,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        logger.info(
            "patch_result_cell student=%s subject=%s exam=%s code=%s clear_empty elapsed_ms=%.1f",
            data.student_id,
            data.subject_id,
            data.exam_type_id,
            data.component_code,
            elapsed_ms,
        )
        return {
            "student_id": data.student_id,
            "subject_id": data.subject_id,
            "subject_name": subject_name,
            "components": [],
            "marks_obtained": None,
            "total_marks": float(sr_empty.total_marks),
            "percentage": None,
            "grade": None,
            "status": sr_empty.status,
            "result_id": None,
            "group_result": group_result,
        }

    now = datetime.utcnow()
    if existing is None:
        # Ensure exam_type exists before insert
        exam_exists = (
            await db.execute(select(ExamType.id).where(ExamType.id == data.exam_type_id))
        ).scalar_one_or_none()
        if exam_exists is None:
            raise ResourceNotFoundException("ExamType", str(data.exam_type_id))
        target_result = Result(
            student_id=data.student_id,
            subject_id=data.subject_id,
            exam_type_id=data.exam_type_id,
            class_id=student.class_id,
            marks_obtained=Decimal("0"),
            total_marks=Decimal("0"),
            status="submitted",
            submitted_by_id=actor_id,
            submitted_at=now,
            scheme_id=active_scheme.id if active_scheme else None,
            academic_year=acad_year,
        )
        db.add(target_result)
        await db.flush()
        stored_components: list[ResultComponent] = []
    else:
        target_result = existing
        stored_components = list(target_result.components)

    comp_by_code = {rc.component_code: rc for rc in stored_components}
    if is_clear:
        old_rc = comp_by_code.pop(data.component_code, None)
        if old_rc is not None:
            await db.delete(old_rc)
    else:
        existing_rc = comp_by_code.get(data.component_code)
        if existing_rc is not None:
            existing_rc.marks_obtained = marks_dec
            existing_rc.mark_status = m_status
        else:
            new_rc = ResultComponent(
                result_id=target_result.id,
                component_code=data.component_code,
                marks_obtained=marks_dec,
                mark_status=m_status,
            )
            db.add(new_rc)
            comp_by_code[data.component_code] = new_rc

    parts_for_calc = {
        code: ComponentMarkInput(
            marks_obtained=rc.marks_obtained,
            mark_status=rc.mark_status or "ENTERED",
        )
        for code, rc in comp_by_code.items()
    }
    sr = compute_subject(parts_for_calc, subj_cfg)

    target_result.marks_obtained = sr.marks_obtained if sr.marks_obtained is not None else Decimal("0")
    target_result.total_marks = sr.total_marks
    target_result.percentage = sr.percentage
    target_result.grade = sr.grade
    target_result.result_status = sr.status
    target_result.status = "submitted"
    target_result.submitted_by_id = actor_id
    target_result.submitted_at = now
    target_result.scheme_id = active_scheme.id if active_scheme else target_result.scheme_id
    target_result.academic_year = acad_year
    target_result.computed_at = now

    await db.commit()
    group_result = await _compute_patch_group_result(
        db,
        active_scheme,
        ss_cfg,
        data.student_id,
        data.exam_type_id,
        acad_year,
        data.subject_id,
        sr,
        ex_show_pf,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    logger.info(
        "patch_result_cell student=%s subject=%s exam=%s code=%s elapsed_ms=%.1f",
        data.student_id,
        data.subject_id,
        data.exam_type_id,
        data.component_code,
        elapsed_ms,
    )

    order_map = {c.component_code: c.display_order for c in config_components}
    ordered_rcs = sorted(
        comp_by_code.values(),
        key=lambda rc: (order_map.get(rc.component_code, 999), rc.component_code),
    )
    return {
        "student_id": data.student_id,
        "subject_id": data.subject_id,
        "subject_name": subject_name,
        "components": [
            {
                "component_code": rc.component_code,
                "marks_obtained": float(rc.marks_obtained) if rc.marks_obtained is not None else None,
                "mark_status": rc.mark_status or "ENTERED",
            }
            for rc in ordered_rcs
        ],
        "marks_obtained": float(sr.marks_obtained) if sr.marks_obtained is not None else None,
        "total_marks": float(sr.total_marks) if sr.total_marks is not None else None,
        "percentage": float(sr.percentage) if sr.percentage is not None else None,
        "grade": sr.grade,
        "status": sr.status,
        "result_id": target_result.id,
        "group_result": group_result,
    }


async def get_results_by_status(db: AsyncSession, status: Optional[str] = None) -> List[Result]:
    """Retrieve all results filtered by status, including nested relationships."""
    stmt = select(Result).options(
        joinedload(Result.student).joinedload(Student.school_class),
        joinedload(Result.subject),
        joinedload(Result.exam_type)
    )
    if status:
        stmt = stmt.where(Result.status == status)
        
    result = await db.execute(stmt)
    return list(result.scalars().unique().all())


async def approve_result(db: AsyncSession, result_id: int, admin_id: int, approved: bool) -> Result:
    """Approve or reject a submitted result."""
    stmt = select(Result).options(
        joinedload(Result.student).joinedload(Student.school_class),
        joinedload(Result.subject),
        joinedload(Result.exam_type)
    ).where(Result.id == result_id)
    
    result = await db.execute(stmt)
    db_result = result.scalar_one_or_none()
    if not db_result:
        raise ResourceNotFoundException("Result", str(result_id))
        
    if approved:
        db_result.status = "approved"
    else:
        db_result.status = "rejected"
        
    db_result.approved_by_id = admin_id
    db_result.approved_at = datetime.utcnow()
    await db.commit()
    await db.refresh(db_result)
    return db_result

