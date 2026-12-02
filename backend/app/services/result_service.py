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
from app.schemas.result import ResultCreate, ResultCreateWithComponents

from app.core.exceptions import ResourceNotFoundException, ValidationException, ForbiddenException
from app.services.result_engine import (
    ComponentConfig,
    ExamOverallConfig,
    ExamOverallResult,
    StudentOverallEntry,
    SubjectConfig,
    SubjectResult,
    compute_exam_overall,
    compute_rank,
    compute_subject,
    to_decimal,
)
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
) -> SubjectConfig:
    return SubjectConfig(
        subject_id=subject_id,
        subject_name=subject_name,
        components=tuple(
            ComponentConfig(
                component_code=c.component_code,
                max_marks=to_decimal(c.max_marks),
                display_label=c.display_label,
                display_order=c.display_order,
            )
            for c in sorted(components, key=lambda x: (x.display_order, x.id))
        ),
    )


async def compute_class_exam_results(
    db: AsyncSession,
    class_id: int,
    exam_type_id: int,
) -> ClassExamComputation:
    """Load class, configured subjects/components, students, and marks from DB,
    then delegate all subject, overall, and rank calculations to result_engine.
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

    # Real source of class-subject mapping: class_subjects table
    subjects_stmt = (
        select(Subject)
        .join(class_subjects, Subject.id == class_subjects.c.subject_id)
        .where(class_subjects.c.class_id == class_id)
        .order_by(Subject.subject_name)
    )
    subjects = list((await db.scalars(subjects_stmt)).all())
    subject_map = {s.id: s for s in subjects}

    students = list(
        (await db.scalars(select(Student).where(Student.class_id == class_id))).all()
    )
    students.sort(key=lambda s: roll_no_sort_key(s.roll_no, s.id))

    student_ids = [s.id for s in students]
    results: list[Result] = []
    if student_ids:
        results = list(
            (
                await db.scalars(
                    select(Result)
                    .options(joinedload(Result.subject), joinedload(Result.components))
                    .where(
                        Result.student_id.in_(student_ids),
                        Result.exam_type_id == exam_type_id,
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

    smm_records = list(
        (
            await db.scalars(
                select(SubjectExamComponent).where(
                    SubjectExamComponent.class_name == school_class.class_name,
                    SubjectExamComponent.exam_type_id == exam_type_id,
                )
            )
        ).all()
    )
    comps_by_subject_id: dict[int, list[SubjectExamComponent]] = {}
    for c in smm_records:
        comps_by_subject_id.setdefault(c.subject_id, []).append(c)

    subject_configs: dict[int, SubjectConfig] = {
        s.id: _build_subject_config(s.id, s.subject_name, comps_by_subject_id.get(s.id, []))
        for s in subjects
    }

    results_lookup = {(r.student_id, r.subject_id): r for r in results}
    components_lookup: dict[int, dict[str, Decimal]] = {}
    for r in results:
        components_lookup[r.id] = {
            rc.component_code: to_decimal(rc.marks_obtained)
            for rc in (r.components or [])
        }

    configured_subjects = [s for s in subjects if subject_configs[s.id].components]

    subject_results: dict[tuple[int, int], SubjectResult] = {}
    overall_results: dict[int, ExamOverallResult] = {}
    rank_entries: list[StudentOverallEntry] = []

    for student in students:
        stu_subj_results_for_overall: list[SubjectResult] = []
        for subj in subjects:
            cfg = subject_configs[subj.id]
            r = results_lookup.get((student.id, subj.id))
            parts = components_lookup.get(r.id, {}) if r else {}
            sr = compute_subject(parts, cfg)
            subject_results[(student.id, subj.id)] = sr
            if subj in configured_subjects:
                stu_subj_results_for_overall.append(sr)

        overall = compute_exam_overall(stu_subj_results_for_overall, ExamOverallConfig())
        overall_results[student.id] = overall
        rank_entries.append(StudentOverallEntry(student_id=student.id, overall=overall))

    ranks = compute_rank(rank_entries)

    return ClassExamComputation(
        school_class=school_class,
        subjects=subjects,
        subject_configs=subject_configs,
        students=students,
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

        subj_cfg = _build_subject_config(d.subject_id, "", config_components)
        parts = {code: to_decimal(entry.marks_obtained) for code, entry in provided.items()}
        sr = compute_subject(parts, subj_cfg)
        marks_obtained = sr.marks_obtained if sr.marks_obtained is not None else Decimal("0")
        total_marks = sr.total_marks
        percentage = sr.percentage if sr.percentage is not None else Decimal("0")
        grade = sr.grade or "-"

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

    subj_cfg = _build_subject_config(db_result.subject_id, "", config_components)
    parts = {code: to_decimal(entry["marks_obtained"]) for code, entry in provided.items()}
    sr = compute_subject(parts, subj_cfg)
    marks_obtained = sr.marks_obtained if sr.marks_obtained is not None else Decimal("0")
    total_marks = sr.total_marks
    percentage = sr.percentage if sr.percentage is not None else Decimal("0")
    grade = sr.grade or "-"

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

