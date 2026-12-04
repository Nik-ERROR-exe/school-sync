from dataclasses import dataclass
from decimal import Decimal
from sqlalchemy import delete
from sqlalchemy.orm import joinedload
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
from app.models.result_scheme import StudentSubjectEnrollment
from app.schemas.result import ResultCreate, ResultCreateWithComponents

from app.core.date_utils import get_current_academic_year
from app.core.exceptions import ResourceNotFoundException, ValidationException, ForbiddenException
from app.services.result_engine import (
    ComponentConfig,
    ComponentMarkInput,
    ExamConfig,
    ExamOverallConfig,
    ExamOverallResult,
    RankConfig,
    RoundingMode,
    SchemeConfig,
    StudentOverallEntry,
    SubjectConfig,
    SubjectResult,
    compute_component_subset_subject,
    compute_derived_subject,
    compute_exam_overall,
    compute_rank,
    compute_subject,
    resolve_student_subjects,
    to_decimal,
)
from app.services.result_engine.scheme_loader import load_active_scheme
from typing import List, Optional
from datetime import datetime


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


def _build_subject_config(
    subject_id: int,
    subject_name: str,
    components: list[SubjectExamComponent],
    scheme_subject: Optional[SubjectConfig] = None,
    scheme: Optional[SchemeConfig] = None,
) -> SubjectConfig:
    comp_tuple = tuple(
        ComponentConfig(
            component_code=c.component_code,
            max_marks=to_decimal(c.max_marks),
            display_label=c.display_label,
            display_order=c.display_order,
        )
        for c in sorted(components, key=lambda x: (x.display_order, x.id))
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
            grade_scale=scheme_subject.grade_scale,
            rounding_mode=scheme_subject.rounding_mode,
            decimal_places=scheme_subject.decimal_places,
            display_order=scheme_subject.display_order,
        )
    return SubjectConfig(
        subject_id=subject_id,
        subject_name=subject_name,
        components=comp_tuple,
        pass_percentage=scheme.pass_percent if scheme else None,
        grade_scale=scheme.overall_scale if scheme else None,
        rounding_mode=scheme.rounding_mode if scheme else RoundingMode.HALF_UP,
        decimal_places=scheme.percent_decimals if scheme else 2,
    )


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
    school_class = (
        await db.scalars(select(SchoolClass).where(SchoolClass.id == class_id))
    ).first()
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
    scheme_exam: Optional[ExamConfig] = None
    scheme_exam_by_id: dict[int, ExamConfig] = {}
    if scheme:
        scheme_exam_by_id = {e.scheme_exam_id: e for e in scheme.exams}
        for e in scheme.exams:
            if e.exam_type_id == exam_type_id:
                scheme_exam = e
                break

    # Real source of class-subject mapping: class_subjects table
    subjects_stmt = (
        select(Subject)
        .join(class_subjects, Subject.id == class_subjects.c.subject_id)
        .where(class_subjects.c.class_id == class_id)
        .order_by(Subject.subject_name)
    )
    subjects = list((await db.scalars(subjects_stmt)).all())
    subject_map = {s.id: s for s in subjects}

    # Determine which exam_type_ids we need to load Result rows for
    needed_exam_type_ids = {exam_type_id}
    if scheme_exam and scheme_exam.kind == "DERIVED":
        needed_exam_type_ids = {
            src.source_exam_type_id
            for src in scheme_exam.sources
            if src.source_exam_type_id
        }

    # Determine students to load (SECTION vs STANDARD rank scope)
    rank_scope = scheme.rank_scope if scheme else "SECTION"
    if rank_scope == "STANDARD":
        peer_class_ids = list(
            (
                await db.scalars(
                    select(SchoolClass.id).where(
                        SchoolClass.class_name == school_class.class_name
                    )
                )
            ).all()
        )
    else:
        peer_class_ids = [class_id]

    all_scope_students = list(
        (
            await db.scalars(
                select(Student).where(Student.class_id.in_(peer_class_ids))
            )
        ).all()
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
                    .options(joinedload(Result.subject), joinedload(Result.components))
                    .where(
                        Result.student_id.in_(all_student_ids),
                        Result.exam_type_id.in_(needed_exam_type_ids),
                    )
                )
            )
            .unique()
            .all()
        )

    # Also include any subjects present in results that might not be in class_subjects
    for r in results:
        if r.subject and r.subject_id not in subject_map:
            subjects.append(r.subject)
            subject_map[r.subject_id] = r.subject
    subjects.sort(key=lambda s: s.subject_name)

    # Load SubjectExamComponent fallback for any exam_type_id without scheme components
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
    smm_by_exam_subj: dict[tuple[int, int], list[SubjectExamComponent]] = {}
    for c in smm_records:
        smm_by_exam_subj.setdefault((c.exam_type_id, c.subject_id), []).append(c)

    def _subject_cfg_for_exam(subj: Subject, ex_id: int, ex_cfg: Optional[ExamConfig]) -> SubjectConfig:
        ss = scheme_subj_by_id.get(subj.id)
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
                grade_scale=(
                    ss.grade_scale
                    if ss and ss.grade_scale is not None
                    else (scheme.overall_scale if scheme else None)
                ),
                rounding_mode=scheme.rounding_mode if scheme else RoundingMode.HALF_UP,
                decimal_places=scheme.percent_decimals if scheme else 2,
                display_order=ss.display_order if ss else 0,
            )
        return _build_subject_config(
            subj.id,
            subj.subject_name,
            smm_by_exam_subj.get((ex_id, subj.id), []),
            scheme_subject=ss,
            scheme=scheme,
        )

    subject_configs: dict[int, SubjectConfig] = {
        s.id: _subject_cfg_for_exam(s, exam_type_id, scheme_exam) for s in subjects
    }

    results_by_key = {(r.student_id, r.subject_id, r.exam_type_id): r for r in results}
    results_lookup = {
        (r.student_id, r.subject_id): r
        for r in results
        if r.exam_type_id == exam_type_id and r.student_id in {s.id for s in section_students}
    }
    components_lookup: dict[int, dict[str, Decimal]] = {}
    for r in results_lookup.values():
        components_lookup[r.id] = {
            rc.component_code: to_decimal(rc.marks_obtained)
            for rc in (r.components or [])
            if rc.marks_obtained is not None
        }

    overall_cfg = ExamOverallConfig(
        grade_scale=(
            scheme_exam.grade_scale
            if scheme_exam and scheme_exam.grade_scale is not None
            else (scheme.overall_scale if scheme else None)
        ),
        rounding_mode=scheme.rounding_mode if scheme else RoundingMode.HALF_UP,
        decimal_places=scheme.percent_decimals if scheme else 2,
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

    is_derived = bool(scheme_exam and scheme_exam.kind == "DERIVED")
    is_subset = bool(is_derived and scheme_exam and scheme_exam.method == "COMPONENT_SUBSET")
    allowed_subject_ids = (
        set(scheme_exam.subject_filter)
        if scheme_exam and scheme_exam.subject_filter is not None
        else None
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
        for subj in subjects:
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

                sr = compute_derived_subject(
                    source_srs,
                    scheme_exam,
                    subject_configs[subj.id],
                    missing_source_policy=scheme.missing_source_policy if scheme else "USE_AVAILABLE",
                )
            else:
                cfg = subject_configs[subj.id]
                r = results_by_key.get((student.id, subj.id, exam_type_id))
                sr = compute_subject(_extract_part_inputs(r), cfg)

            if student.class_id == class_id:
                subject_results[(student.id, subj.id)] = sr
            if subj.id in student_allowed_ids:
                stu_subj_results_for_overall.append(sr)

        overall = compute_exam_overall(stu_subj_results_for_overall, overall_cfg)
        if slot_reason is not None:
            overall = ExamOverallResult(
                total_obtained=overall.total_obtained,
                total_max=overall.total_max,
                percentage=overall.percentage,
                exact_percentage=overall.exact_percentage,
                grade=None,
                result_status="INCOMPLETE",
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

    return ClassExamComputation(
        school_class=school_class,
        subjects=subjects,
        subject_configs=subject_configs,
        students=section_students,
        results_lookup=results_lookup,
        components_lookup=components_lookup,
        subject_results=subject_results,
        overall_results=overall_results,
        ranks=ranks,
    )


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
) -> list[SubjectExamComponent]:
    stmt = (
        select(SubjectExamComponent)
        .where(
            SubjectExamComponent.class_name == class_name,
            SubjectExamComponent.subject_id == subject_id,
            SubjectExamComponent.exam_type_id == exam_type_id,
        )
        .order_by(SubjectExamComponent.display_order, SubjectExamComponent.id)
    )
    return list((await db.scalars(stmt)).all())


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

    # 4. Existing results for the batch
    existing_results = (await db.scalars(
        select(Result).where(
            Result.student_id.in_(student_ids),
            Result.subject_id.in_(subject_ids),
            Result.exam_type_id.in_(exam_type_ids)
        )
    )).all()
    existing_map = {(r.student_id, r.subject_id, r.exam_type_id): r for r in existing_results}

    # 5. All needed SubjectExamComponent rows in ONE query
    class_names = {c for c in student_class_name_map.values() if c}
    comp_stmt = select(SubjectExamComponent).where(
        SubjectExamComponent.class_name.in_(class_names),
        SubjectExamComponent.subject_id.in_(subject_ids),
        SubjectExamComponent.exam_type_id.in_(exam_type_ids),
    )
    all_components = (await db.scalars(comp_stmt)).all()

    components_by_key: dict[tuple, list[SubjectExamComponent]] = {}
    for c in all_components:
        components_by_key.setdefault(
            (c.class_name, c.subject_id, c.exam_type_id), []
        ).append(c)
    for v in components_by_key.values():
        v.sort(key=lambda c: (c.display_order, c.id))

    # 6. Validate + persist
    results = []
    now = datetime.utcnow()
    for d in results_data:
        c_name = student_class_name_map.get(d.student_id)
        key = (c_name, d.subject_id, d.exam_type_id)
        config_components = components_by_key.get(key, [])

        if not config_components:
            raise ValidationException(
                f"No components configured for class '{c_name}', "
                f"subject ID {d.subject_id}, exam type ID "
                f"{d.exam_type_id}. Configure them first."
            )

        config_by_code = {c.component_code: c for c in config_components}
        provided = {c.component_code: c for c in d.components}

        for code in provided:
            if code not in config_by_code:
                raise ValidationException(
                    f"Component '{code}' is not configured for class "
                    f"'{c_name}', subject {d.subject_id}, exam "
                    f"{d.exam_type_id}."
                )

        for code, entry in provided.items():
            marks_dec = to_decimal(entry.marks_obtained)
            if marks_dec < 0:
                raise ValidationException(
                    f"Component '{code}' marks_obtained "
                    f"({entry.marks_obtained}) cannot be negative."
                )
            component_max = to_decimal(config_by_code[code].max_marks)
            if marks_dec > component_max:
                raise ValidationException(
                    f"Component '{code}' marks_obtained "
                    f"({entry.marks_obtained}) exceeds configured max_marks "
                    f"({component_max}) for class '{c_name}', subject "
                    f"{d.subject_id}, exam {d.exam_type_id}."
                )

        acad_year = get_current_academic_year()
        active_scheme = await load_active_scheme(db, c_name, acad_year) if c_name else None
        ss_cfg = next((s for s in active_scheme.subjects if s.subject_id == d.subject_id), None) if active_scheme else None
        subj_cfg = _build_subject_config(d.subject_id, "", config_components, scheme_subject=ss_cfg, scheme=active_scheme)
        parts = {code: to_decimal(entry.marks_obtained) for code, entry in provided.items()}
        sr = compute_subject(parts, subj_cfg)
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

        for code, entry in provided.items():
            db.add(ResultComponent(
                result_id=target_result.id,
                component_code=code,
                marks_obtained=entry.marks_obtained,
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

    stmt = select(Result).options(
        joinedload(Result.student).joinedload(Student.school_class),
        joinedload(Result.subject),
        joinedload(Result.exam_type)
    ).where(Result.id == result_id)

    res = await db.execute(stmt)
    db_result = res.scalar_one_or_none()
    if not db_result:
        raise ResourceNotFoundException("Result", str(result_id))

    class_name = db_result.student.school_class.class_name if db_result.student and db_result.student.school_class else None
    if not class_name:
        raise ValidationException("Student class not found for max marks lookup")

    config_components = await get_subject_components(
        db, class_name, db_result.subject_id, db_result.exam_type_id
    )
    if not config_components:
        raise ValidationException(
            f"No components configured for class '{class_name}', "
            f"subject ID {db_result.subject_id}, exam type ID "
            f"{db_result.exam_type_id}. Configure them first."
        )

    config_by_code = {c.component_code: c for c in config_components}
    provided = {c["component_code"]: c for c in data["components"]}

    for code in provided:
        if code not in config_by_code:
            raise ValidationException(
                f"Component '{code}' is not configured for class "
                f"'{class_name}', subject {db_result.subject_id}, exam "
                f"{db_result.exam_type_id}."
            )

    for code, entry in provided.items():
        marks_dec = to_decimal(entry["marks_obtained"])
        if marks_dec < 0:
            raise ValidationException(
                f"Component '{code}' marks_obtained "
                f"({entry['marks_obtained']}) cannot be negative."
            )
        component_max = to_decimal(config_by_code[code].max_marks)
        if marks_dec > component_max:
            raise ValidationException(
                f"Component '{code}' marks_obtained "
                f"({entry['marks_obtained']}) exceeds configured max_marks "
                f"({component_max}) for class '{class_name}', subject "
                f"{db_result.subject_id}, exam {db_result.exam_type_id}."
            )

    acad_year = get_current_academic_year()
    active_scheme = await load_active_scheme(db, class_name, acad_year)
    ss_cfg = next((s for s in active_scheme.subjects if s.subject_id == db_result.subject_id), None) if active_scheme else None
    subj_cfg = _build_subject_config(db_result.subject_id, "", config_components, scheme_subject=ss_cfg, scheme=active_scheme)
    parts = {code: to_decimal(entry["marks_obtained"]) for code, entry in provided.items()}
    sr = compute_subject(parts, subj_cfg)
    marks_obtained = sr.marks_obtained if sr.marks_obtained is not None else Decimal("0")
    total_marks = sr.total_marks
    percentage = sr.percentage
    grade = sr.grade

    await db.execute(
        delete(ResultComponent).where(ResultComponent.result_id == db_result.id)
    )
    for code, entry in provided.items():
        db.add(ResultComponent(
            result_id=db_result.id,
            component_code=code,
            marks_obtained=entry["marks_obtained"],
        ))

    db_result.marks_obtained = marks_obtained
    db_result.total_marks = total_marks
    db_result.percentage = percentage
    db_result.grade = grade
    db_result.scheme_id = active_scheme.id if active_scheme else db_result.scheme_id
    db_result.academic_year = acad_year
    db_result.result_status = sr.status
    db_result.computed_at = datetime.utcnow()

    if "status" in data:
        db_result.status = data["status"]

    await db.commit()
    await db.refresh(db_result)
    return db_result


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

