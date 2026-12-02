"""Unit and integration tests for the pure result_engine and unified consumers."""
from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.main import app
from app.models.exam_type import ExamType
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.subject_exam_component import SubjectExamComponent
from app.models.teacher import Teacher
from app.schemas.result import ResultCreateWithComponents
from app.schemas.result_component import ResultComponentEntry
from app.services.result_engine import (
    ComponentConfig,
    ExamOverallConfig,
    GradeBand,
    RoundingMode,
    StudentOverallEntry,
    SubjectConfig,
    compute_exam_overall,
    compute_rank,
    compute_subject,
    lookup_grade,
    round_decimal,
)
from app.services.result_service import create_result_batch_with_components


def test_rounding_half_up_and_modes():
    assert round_decimal("42.5", 0, RoundingMode.HALF_UP) == Decimal("43")
    assert round_decimal("41.5", 0, RoundingMode.HALF_UP) == Decimal("42")
    assert round_decimal("45.5", 0, RoundingMode.HALF_UP) == Decimal("46")

    assert round_decimal("42.5", 0, RoundingMode.HALF_EVEN) == Decimal("42")
    assert round_decimal("41.5", 0, RoundingMode.HALF_EVEN) == Decimal("42")
    assert round_decimal("42.1", 0, RoundingMode.UP) == Decimal("43")
    assert round_decimal("42.9", 0, RoundingMode.DOWN) == Decimal("42")


def test_grade_boundaries_and_exact_percentage():
    assert lookup_grade(Decimal("100")) == "A1"
    assert lookup_grade(Decimal("91")) == "A1"
    assert lookup_grade(Decimal("90.99")) == "A2"
    assert lookup_grade(Decimal("81")) == "A2"
    assert lookup_grade(Decimal("80.99")) == "B1"
    assert lookup_grade(Decimal("71")) == "B1"
    assert lookup_grade(Decimal("70.99")) == "B2"
    assert lookup_grade(Decimal("61")) == "B2"
    assert lookup_grade(Decimal("60.99")) == "C1"
    assert lookup_grade(Decimal("51")) == "C1"
    assert lookup_grade(Decimal("50.99")) == "C2"
    assert lookup_grade(Decimal("41")) == "C2"
    assert lookup_grade(Decimal("40.99")) == "D"
    assert lookup_grade(Decimal("0")) == "D"

    # Custom bands passed as data
    custom = [
        GradeBand("DIST", Decimal("75")),
        GradeBand("PASS", Decimal("35")),
        GradeBand("FAIL", Decimal("0")),
    ]
    assert lookup_grade(Decimal("75"), custom) == "DIST"
    assert lookup_grade(Decimal("50"), custom) == "PASS"

    # Exact percentage 90.995% displays as 91.00% but grade is looked up on exact 90.995 -> A2
    cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("2000")),),
    )
    res = compute_subject({"MAIN": Decimal("1819.9")}, cfg)
    assert res.percentage == Decimal("91.00")
    assert res.grade == "A2"


def test_pass_fail_at_exact_35_percent():
    cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("100")),),
    )
    pass_res = compute_subject({"MAIN": Decimal("35")}, cfg)
    assert pass_res.status == "PASS"
    assert pass_res.grade == "D"

    fail_res = compute_subject({"MAIN": Decimal("34.99")}, cfg)
    assert fail_res.status == "FAIL"
    assert fail_res.grade == "D"


def test_incomplete_subject_and_overall():
    s1_cfg = SubjectConfig(
        subject_id=1,
        components=(
            ComponentConfig("TH", Decimal("80")),
            ComponentConfig("OR", Decimal("20")),
        ),
    )
    s2_cfg = SubjectConfig(
        subject_id=2,
        components=(ComponentConfig("MAIN", Decimal("100")),),
    )

    # Missing OR component -> subject INCOMPLETE, no grade
    s1_res = compute_subject({"TH": Decimal("70")}, s1_cfg)
    assert s1_res.marks_obtained == Decimal("70.00")
    assert s1_res.total_marks == Decimal("100.00")
    assert s1_res.status == "INCOMPLETE"
    assert s1_res.grade is None

    # Complete s2
    s2_res = compute_subject({"MAIN": Decimal("90")}, s2_cfg)
    assert s2_res.status == "PASS"

    overall = compute_exam_overall([s1_res, s2_res], ExamOverallConfig())
    assert overall.total_obtained == Decimal("160.00")
    assert overall.total_max == Decimal("200.00")
    assert overall.percentage == Decimal("80.00")
    assert overall.result_status == "INCOMPLETE"
    assert overall.grade is None


def test_rank_ties_and_failed_students_ranked():
    cfg_pass = SubjectConfig(1, components=(ComponentConfig("M", Decimal("100")),))
    cfg_fail = SubjectConfig(2, components=(ComponentConfig("M", Decimal("100")),))

    def make_overall(m1: int, m2: int):
        return compute_exam_overall(
            [
                compute_subject({"M": Decimal(m1)}, cfg_pass),
                compute_subject({"M": Decimal(m2)}, cfg_fail),
            ]
        )

    entries = [
        StudentOverallEntry(1, make_overall(90, 90)),  # 90% PASS -> Rank 1
        StudentOverallEntry(2, make_overall(80, 80)),  # 80% PASS -> Rank 2
        StudentOverallEntry(3, make_overall(100, 60)), # 80% PASS -> Rank 2
        StudentOverallEntry(4, make_overall(90, 20)),  # 55% FAIL (20 < 35%) -> Rank 4
    ]
    ranks = compute_rank(entries)
    assert ranks == {1: 1, 2: 2, 3: 2, 4: 4}


@pytest.mark.asyncio
async def test_api_excel_export_and_engine_give_identical_overall(
    db: AsyncSession,
    async_client,
):
    admin = Teacher(
        teacher_id="ADM999",
        name="Admin",
        email="adm999@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    db.add(admin)
    await db.flush()

    klass = SchoolClass(class_name="5", division="A")
    db.add(klass)
    await db.flush()

    s1 = Subject(subject_name="English", code="ENG5")
    s2 = Subject(subject_name="Math", code="MAT5")
    db.add_all([s1, s2])
    await db.flush()

    await db.execute(
        insert(class_subjects).values(
            [
                {"class_id": klass.id, "subject_id": s1.id},
                {"class_id": klass.id, "subject_id": s2.id},
            ]
        )
    )

    exam = ExamType(name="Unit 1")
    db.add(exam)
    await db.flush()

    db.add_all([
        SubjectExamComponent(
            class_name=klass.class_name,
            subject_id=s1.id,
            exam_type_id=exam.id,
            component_code="MAIN",
            display_label="Main",
            max_marks=Decimal("50"),
            display_order=1,
        ),
        SubjectExamComponent(
            class_name=klass.class_name,
            subject_id=s2.id,
            exam_type_id=exam.id,
            component_code="MAIN",
            display_label="Main",
            max_marks=Decimal("50"),
            display_order=1,
        ),
    ])

    # Non-numeric roll_no to verify safe sorting
    st1 = Student(roll_no="A-1", name="Alpha", class_id=klass.id)
    st2 = Student(roll_no="2", name="Beta", class_id=klass.id)
    db.add_all([st1, st2])
    await db.commit()

    # Only enter English for st1 (Math is missing -> INCOMPLETE, max still 100)
    # Enter both for st2: 40/50 and 15/50 -> 55/100 = 55%, FAIL (15/50 = 30% < 35%)
    await create_result_batch_with_components(
        db,
        [
            ResultCreateWithComponents(
                student_id=st1.id,
                subject_id=s1.id,
                exam_type_id=exam.id,
                components=[ResultComponentEntry(component_code="MAIN", marks_obtained=45)],
            ),
            ResultCreateWithComponents(
                student_id=st2.id,
                subject_id=s1.id,
                exam_type_id=exam.id,
                components=[ResultComponentEntry(component_code="MAIN", marks_obtained=40)],
            ),
            ResultCreateWithComponents(
                student_id=st2.id,
                subject_id=s2.id,
                exam_type_id=exam.id,
                components=[ResultComponentEntry(component_code="MAIN", marks_obtained=15)],
            ),
        ],
        admin.id,
        is_admin=True,
    )

    # Pure engine expectation for st2
    eng_s1 = compute_subject({"MAIN": 40}, SubjectConfig(s1.id, components=(ComponentConfig("MAIN", Decimal("50")),)))
    eng_s2 = compute_subject({"MAIN": 15}, SubjectConfig(s2.id, components=(ComponentConfig("MAIN", Decimal("50")),)))
    eng_ov = compute_exam_overall([eng_s1, eng_s2])

    app.dependency_overrides[require_admin] = lambda: admin
    try:
        api_res = await async_client.get(f"/api/v1/admin/results/class/{klass.id}/exam/{exam.id}")
        assert api_res.status_code == 200, api_res.text
        data = api_res.json()

        by_id = {s["student_id"]: s for s in data["students"]}
        assert by_id[st1.id]["total_obtained"] == 45.0
        assert by_id[st1.id]["total_max"] == 100.0
        assert by_id[st1.id]["result_status"] == "INCOMPLETE"
        assert by_id[st1.id]["grade"] is None
        assert by_id[st1.id]["rank"] is None

        assert by_id[st2.id]["total_obtained"] == float(eng_ov.total_obtained)
        assert by_id[st2.id]["total_max"] == float(eng_ov.total_max)
        assert by_id[st2.id]["percentage"] == float(eng_ov.percentage)
        assert by_id[st2.id]["grade"] == eng_ov.grade
        assert by_id[st2.id]["result_status"] == eng_ov.result_status == "FAIL"
        assert by_id[st2.id]["rank"] == 1

        exp_res = await async_client.get(f"/api/v1/admin/results/export?class_id={klass.id}&exam_type_id={exam.id}&format=excel")
        assert exp_res.status_code == 200, exp_res.text
        wb = openpyxl.load_workbook(BytesIO(exp_res.content))
        ws = wb.active

        # Row 5 is numeric roll_no "2" (Beta), Row 6 is non-numeric "A-1" (Alpha)
        assert str(ws.cell(row=5, column=1).value) == "2"
        # Trailing cols: Total, %, Grade, Result
        max_col = ws.max_column
        assert float(ws.cell(row=5, column=max_col - 3).value) == float(eng_ov.total_obtained)
        assert float(ws.cell(row=5, column=max_col - 2).value) == float(eng_ov.percentage)
        assert ws.cell(row=5, column=max_col - 1).value == eng_ov.grade
        assert ws.cell(row=5, column=max_col).value == eng_ov.result_status
    finally:
        app.dependency_overrides.pop(require_admin, None)
