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
    StudentSubjectEnrollment,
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


@pytest.mark.asyncio
async def test_migration_c_columns_final_exam_index_and_enrollment_unique(db: AsyncSession):
    klass = SchoolClass(class_name="6", division="A")
    subj = Subject(subject_name="Art", code="ART6")
    e1 = ExamType(name="Sem 1", category="SEMESTER")
    e2 = ExamType(name="Sem 2", category="SEMESTER")
    e_pat = ExamType(name="PAT", category="UNIT")
    scale = GradingScale(name="PAT Scale", basis="MARKS")
    db.add_all([klass, subj, e1, e2, e_pat, scale])
    await db.flush()

    student = Student(roll_no="1", name="Student 1", class_id=klass.id)
    scheme = ResultScheme(class_name="6", academic_year="2026-27", version=1, status="DRAFT")
    db.add_all([student, scheme])
    await db.flush()

    scheme_id = scheme.id
    student_id = student.id
    subj_id = subj.id
    e1_id = e1.id
    e2_id = e2.id
    e_pat_id = e_pat.id
    scale_id = scale.id

    ss = SchemeSubject(
        scheme_id=scheme_id,
        subject_id=subj_id,
        kind="SCORED",
        pass_marks=Decimal("18.00"),
        counts_in_pass=False,
    )
    se_pat = SchemeExam(
        scheme_id=scheme_id,
        exam_type_id=e_pat_id,
        kind="DERIVED",
        method="COMPONENT_SUBSET",
        component_filter="ORAL,WRITTEN",
        subject_filter=str(subj_id),
        grade_scale_id=scale_id,
        pass_marks=Decimal("18.00"),
        is_final=False,
        display_order=1,
    )
    se_final = SchemeExam(
        scheme_id=scheme_id,
        exam_type_id=e2_id,
        kind="DIRECT",
        is_final=True,
        display_order=2,
    )
    db.add_all([ss, se_pat, se_final])
    await db.commit()

    assert ss.pass_marks == Decimal("18.00")
    assert ss.counts_in_pass is False
    assert se_pat.method == "COMPONENT_SUBSET"
    assert se_pat.component_filter == "ORAL,WRITTEN"

    # Second is_final=True exam in same scheme must violate uq_one_final_exam
    db.add(
        SchemeExam(
            scheme_id=scheme_id,
            exam_type_id=e1_id,
            kind="DIRECT",
            is_final=True,
            display_order=3,
        )
    )
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()

    # Enrollment unique key uq_enrollment (student_id, academic_year, subject_id)
    db.add(
        StudentSubjectEnrollment(
            student_id=student_id,
            academic_year="2026-27",
            subject_id=subj_id,
            slot_code="LANG2",
        )
    )
    await db.commit()

    db.add(
        StudentSubjectEnrollment(
            student_id=student_id,
            academic_year="2026-27",
            subject_id=subj_id,
            slot_code="LANG2",
        )
    )
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


def test_all_alembic_revision_ids_fit_in_varchar_32():
    import ast
    from pathlib import Path

    versions_dir = Path(__file__).resolve().parent.parent / "alembic" / "versions"
    for path in sorted(versions_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            target_id = None
            val_node = None
            if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == "revision":
                target_id = "revision"
                val_node = node.value
            elif isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "revision" for t in node.targets):
                target_id = "revision"
                val_node = node.value
            if target_id == "revision" and isinstance(val_node, ast.Constant) and isinstance(val_node.value, str):
                assert len(val_node.value) <= 32, (
                    f"{path.name} revision {val_node.value!r} is {len(val_node.value)} chars (> 32)"
                )
