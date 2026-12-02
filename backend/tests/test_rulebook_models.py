"""Tests for rulebook SQLAlchemy models, constraints, and academic year helper."""
from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.date_utils import get_current_academic_year
from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
from app.models.result_scheme import (
    GradeBand,
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeExamSource,
    SchemeSubject,
)
from app.models.school_class import SchoolClass
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher


def test_get_current_academic_year():
    assert get_current_academic_year("2026-04-01") == "2026-27"
    assert get_current_academic_year("2025-06-15") == "2025-26"
    assert get_current_academic_year("invalid") == ""


@pytest.mark.asyncio
async def test_rulebook_models_and_one_active_scheme_constraint(db: AsyncSession):
    scale = GradingScale(name="Standard 7-Tier", basis="PERCENT")
    db.add(scale)
    await db.flush()
    scale_id = scale.id

    band = GradeBand(
        scale_id=scale_id,
        grade="A1",
        min_value=Decimal("91.00"),
        is_fail=False,
        sort_order=1,
    )
    db.add(band)

    s1 = ResultScheme(
        class_name="8",
        academic_year="2026-27",
        version=1,
        name="Std 8 Scheme v1",
        status="ACTIVE",
        overall_scale_id=scale_id,
    )
    db.add(s1)
    await db.commit()

    # Second ACTIVE scheme for same class_name + academic_year must fail
    s2 = ResultScheme(
        class_name="8",
        academic_year="2026-27",
        version=2,
        name="Std 8 Scheme v2",
        status="ACTIVE",
        overall_scale_id=scale_id,
    )
    db.add(s2)
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()

    # DRAFT version 2 for same class_name + academic_year is allowed
    s2_draft = ResultScheme(
        class_name="8",
        academic_year="2026-27",
        version=2,
        name="Std 8 Scheme v2",
        status="DRAFT",
        overall_scale_id=scale_id,
    )
    db.add(s2_draft)
    await db.commit()


@pytest.mark.asyncio
async def test_scheme_hierarchy_and_nullable_result_fields(db: AsyncSession):
    teacher = Teacher(
        teacher_id="T900",
        name="Rulebook Teacher",
        email="rb@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    klass = SchoolClass(class_name="7", division="A")
    subj = Subject(subject_name="Science", code="SCI7")
    e_unit = ExamType(name="Unit Test 1", category="UNIT")
    e_term = ExamType(name="Term 1", category="SEMESTER")
    db.add_all([teacher, klass, subj, e_unit, e_term])
    await db.flush()

    student = Student(roll_no="1", name="Stu", class_id=klass.id)
    scheme = ResultScheme(
        class_name="7",
        academic_year="2026-27",
        version=1,
        status="ACTIVE",
        created_by=teacher.id,
    )
    db.add_all([student, scheme])
    await db.flush()

    se_unit = SchemeExam(scheme_id=scheme.id, exam_type_id=e_unit.id, kind="DIRECT", display_order=1)
    se_term = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=e_term.id,
        kind="DERIVED",
        method="AVERAGE_MARKS",
        display_order=2,
    )
    db.add_all([se_unit, se_term])
    await db.flush()

    db.add(SchemeExamSource(derived_exam_id=se_term.id, source_exam_id=se_unit.id))
    db.add(SchemeSubject(scheme_id=scheme.id, subject_id=subj.id, kind="SCORED"))
    db.add(
        SchemeComponent(
            scheme_exam_id=se_unit.id,
            subject_id=subj.id,
            code="WRITTEN",
            display_label="Written",
            max_marks=Decimal("50.00"),
        )
    )

    # Result with nullable grade/percentage and ResultComponent with NOT_ENTERED + NULL marks
    res = Result(
        student_id=student.id,
        subject_id=subj.id,
        exam_type_id=e_unit.id,
        class_id=klass.id,
        marks_obtained=Decimal("0"),
        total_marks=Decimal("50"),
        percentage=None,
        grade=None,
        status="submitted",
        submitted_by_id=teacher.id,
        scheme_id=scheme.id,
        academic_year="2026-27",
        result_status="INCOMPLETE",
    )
    db.add(res)
    await db.flush()

    rc = ResultComponent(
        result_id=res.id,
        component_code="WRITTEN",
        marks_obtained=None,
        mark_status="NOT_ENTERED",
    )
    db.add(rc)
    await db.commit()

    assert res.scheme_id == scheme.id
    assert res.grade is None
    assert rc.mark_status == "NOT_ENTERED"
    assert rc.marks_obtained is None
