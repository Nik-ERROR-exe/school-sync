"""Tests for exam-level grade scales, unit-exam grade suppression, and Std 5, 9, 10 unit exams."""
from decimal import Decimal
from io import BytesIO
from openpyxl import load_workbook
import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.date_utils import get_current_academic_year
from app.main import app
from app.models.exam_type import ExamType
from app.models.result_scheme import (
    GradeBand,
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeSubject,
    SchemeSubjectGroup,
)
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache


async def _create_percent_scale(
    db: AsyncSession, name: str, bands: list[tuple[str, int, str | None, bool]]
) -> GradingScale:
    scale = GradingScale(name=name, basis="PERCENT")
    db.add(scale)
    await db.flush()
    for idx, (g, mv, rmk, is_fail) in enumerate(bands, start=1):
        db.add(
            GradeBand(
                scale_id=scale.id,
                grade=g,
                min_value=Decimal(mv),
                remark=rmk,
                is_fail=is_fail,
                sort_order=idx,
            )
        )
    await db.flush()
    return scale


async def _patch_total_marks(
    client, student_id: int, exam_type_id: int, entries: list[tuple[Subject, int]]
):
    last = None
    for subj, val in entries:
        resp = await client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": student_id,
                "subject_id": subj.id,
                "exam_type_id": exam_type_id,
                "component_code": "TOTAL",
                "marks_obtained": val,
                "mark_status": "ENTERED",
            },
        )
        assert resp.status_code == 200, resp.text
        last = resp.json()
    return last


@pytest.mark.asyncio
async def test_exam_grade_scale_persists_put_get_and_copy(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id="ADM_EXSC",
        name="Admin ExSc",
        email="admexsc@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    sem1 = ExamType(name="Semester 1", category="SEMESTER")
    overall_sc = await _create_percent_scale(
        db, "EXSC_OVERALL", [("A", 75, None, False), ("C", 50, None, False), ("D", 0, None, False)]
    )
    unit_sc = await _create_percent_scale(
        db, "EXSC_UNIT", [("A", 75, None, False), ("C", 49, None, False), ("D", 0, None, False)]
    )
    db.add_all([admin, ut1, sem1])
    await db.flush()

    scheme = ResultScheme(
        class_name="9",
        academic_year=get_current_academic_year(),
        version=1,
        name="Std 9 Copy Scale",
        status="DRAFT",
        overall_scale_id=overall_sc.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    try:
        put_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{scheme.id}/exams",
            json={
                "exams": [
                    {
                        "exam_type_id": ut1.id,
                        "kind": "DIRECT",
                        "display_order": 1,
                        "is_final": False,
                        "show_pass_fail": False,
                        "grade_scale_id": unit_sc.id,
                    },
                    {
                        "exam_type_id": sem1.id,
                        "kind": "DIRECT",
                        "display_order": 2,
                        "is_final": True,
                        "show_pass_fail": True,
                        "grade_scale_id": None,
                    },
                ]
            },
        )
        assert put_res.status_code == 200, put_res.text

        get_res = await async_client.get(f"/api/v1/admin/result-schemes/{scheme.id}")
        assert get_res.status_code == 200
        by_et = {e["exam_type_id"]: e for e in get_res.json()["exams"]}
        assert by_et[ut1.id]["grade_scale_id"] == unit_sc.id
        assert by_et[sem1.id]["grade_scale_id"] is None

        copy_res = await async_client.post(
            f"/api/v1/admin/result-schemes/{scheme.id}/copy",
            json={"target_class_name": "9", "target_academic_year": scheme.academic_year},
        )
        assert copy_res.status_code == 201, copy_res.text
        copied_by_et = {e["exam_type_id"]: e for e in copy_res.json()["exams"]}
        assert copied_by_et[ut1.id]["grade_scale_id"] == unit_sc.id
        assert copied_by_et[sem1.id]["grade_scale_id"] is None
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_std9_unit_scale_and_semester_comparison(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    acad_year = get_current_academic_year()
    admin = Teacher(
        teacher_id="ADM_U9",
        name="Admin U9",
        email="admu9@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    cls_9a = SchoolClass(class_name="9", division="A")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    sem1 = ExamType(name="Semester 1", category="SEMESTER")

    subjs = [
        Subject(subject_name="Marathi", code="MAR"),
        Subject(subject_name="Hindi", code="HIN"),
        Subject(subject_name="English", code="ENG"),
        Subject(subject_name="Maths-1", code="MATH1"),
        Subject(subject_name="Maths-2", code="MATH2"),
        Subject(subject_name="Science-1", code="SCI1"),
        Subject(subject_name="Science-2", code="SCI2"),
        Subject(subject_name="History", code="HIST"),
        Subject(subject_name="Geography", code="GEOG"),
    ]
    db.add_all([admin, cls_9a, ut1, sem1, *subjs])
    await db.flush()

    await db.execute(
        insert(class_subjects).values([{"class_id": cls_9a.id, "subject_id": s.id} for s in subjs])
    )
    stu1 = Student(roll_no="1", name="Stu 9-1", class_id=cls_9a.id)
    stu2 = Student(roll_no="2", name="Stu 9-2", class_id=cls_9a.id)
    db.add_all([stu1, stu2])

    sem_scale = await _create_percent_scale(
        db,
        "STD_9_SEM_C50",
        [
            ("A", 75, "Excellent", False),
            ("B", 60, "Very Good", False),
            ("C", 50, "Good", False),
            ("D", 35, "Average", False),
            ("E", 0, "Unsatisfactory", True),
        ],
    )
    unit_scale = await _create_percent_scale(
        db,
        "STD_9_10_UNIT_TEST",
        [
            ("A", 75, "Excellent", False),
            ("B", 60, "Very Good", False),
            ("C", 49, "Good", False),
            ("D", 35, "Average", False),
            ("E", 0, "Unsatisfactory", False),
        ],
    )

    scheme = ResultScheme(
        class_name="9",
        academic_year=acad_year,
        version=1,
        name="Std 9 Unit & Sem",
        status="ACTIVE",
        overall_scale_id=sem_scale.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.flush()

    se_ut1 = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=ut1.id,
        kind="DIRECT",
        display_order=1,
        is_final=False,
        show_pass_fail=False,
        grade_scale_id=unit_scale.id,
    )
    se_sem1 = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=sem1.id,
        kind="DIRECT",
        display_order=2,
        is_final=True,
        show_pass_fail=True,
        grade_scale_id=None,
    )
    db.add_all([se_ut1, se_sem1])
    await db.flush()

    grp_math = SchemeSubjectGroup(scheme_id=scheme.id, code="MATH", name_en="Mathematics", counts_in_total=True, counts_in_pass=True, display_order=1)
    grp_sci = SchemeSubjectGroup(scheme_id=scheme.id, code="SCI", name_en="Science", counts_in_total=True, counts_in_pass=True, display_order=2)
    grp_ssci = SchemeSubjectGroup(scheme_id=scheme.id, code="S-SCI", name_en="Social Science", counts_in_total=True, counts_in_pass=True, display_order=3)
    db.add_all([grp_math, grp_sci, grp_ssci])
    await db.flush()

    grp_for = {
        "MATH1": grp_math.id, "MATH2": grp_math.id,
        "SCI1": grp_sci.id, "SCI2": grp_sci.id,
        "HIST": grp_ssci.id, "GEOG": grp_ssci.id,
    }
    for idx, s in enumerate(subjs, start=1):
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.id,
                kind="SCORED",
                counts_in_total=True,
                counts_in_pass=True,
                group_id=grp_for.get(s.code),
                display_order=idx,
            )
        )
        for se in (se_ut1, se_sem1):
            db.add(
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="TOTAL",
                    display_label="Total",
                    max_marks=Decimal("20"),
                    display_order=1,
                )
            )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    try:
        # Student 1: 13+13+16 + (13+11) + (18+18) + (14+10) = 126 / 180 = 70% -> B
        cell_resp = await _patch_total_marks(
            async_client, stu1.id, ut1.id, list(zip(subjs, [13, 13, 16, 13, 11, 18, 18, 14, 10]))
        )
        assert cell_resp["grade"] is None
        assert cell_resp["status"] is None
        assert cell_resp["group_result"]["grade"] is None
        assert cell_resp["group_result"]["status"] is None

        # Student 2: 89 / 180 = 49.44% -> C in Unit (49%), D in Semester (50%)
        marks_89 = [10, 10, 10, 10, 10, 10, 10, 10, 9]
        await _patch_total_marks(async_client, stu2.id, ut1.id, list(zip(subjs, marks_89)))
        await _patch_total_marks(async_client, stu2.id, sem1.id, list(zip(subjs, marks_89)))

        ut_grid = (await async_client.get(f"/api/v1/admin/results/class/{cls_9a.id}/exam/{ut1.id}")).json()
        assert ut_grid["show_pass_fail"] is False
        by_roll_ut = {s["roll_no"]: s for s in ut_grid["students"]}

        assert by_roll_ut["1"]["total_obtained"] == 126.0
        assert by_roll_ut["1"]["total_max"] == 180.0
        assert by_roll_ut["1"]["percentage"] == 70.0
        assert by_roll_ut["1"]["grade"] == "B"
        assert by_roll_ut["1"]["result_status"] is None
        assert all(sr["grade"] is None for sr in by_roll_ut["1"]["subjects"])
        assert all(gr["grade"] is None for gr in by_roll_ut["1"]["group_results"].values())

        assert by_roll_ut["2"]["total_obtained"] == 89.0
        assert by_roll_ut["2"]["percentage"] == 49.44
        assert by_roll_ut["2"]["grade"] == "C"
        assert by_roll_ut["2"]["result_status"] is None

        sem_grid = (await async_client.get(f"/api/v1/admin/results/class/{cls_9a.id}/exam/{sem1.id}")).json()
        by_roll_sem = {s["roll_no"]: s for s in sem_grid["students"]}
        assert by_roll_sem["2"]["total_obtained"] == 89.0
        assert by_roll_sem["2"]["percentage"] == 49.44
        assert by_roll_sem["2"]["grade"] == "D"
        assert by_roll_sem["2"]["result_status"] == "PASS"

        # Excel export hides group Grade/Result columns when show_pass_fail = false
        exp = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls_9a.id}&exam_type_id={ut1.id}&format=excel"
        )
        assert exp.status_code == 200
        wb = load_workbook(BytesIO(exp.content))
        ws = wb.active
        sub_headers = [ws.cell(row=5, column=c).value for c in range(1, ws.max_column + 1)]
        # Only overall Grade header in row 3; row 5 has no group "Grade" or "Result"
        assert "Result" not in sub_headers
        assert sub_headers.count("Grade") == 0
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_std10_unit_exam_240_with_unit_scale(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    acad_year = get_current_academic_year()
    admin = Teacher(
        teacher_id="ADM_U10",
        name="Admin U10",
        email="admu10@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    cls_10a = SchoolClass(class_name="10", division="A")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")

    # 9 subjects: MAR(40), HIN(40), ENG(40), MATH1(20)+MATH2(20), SCI1(20)+SCI2(20), HIST(20)+GEOG(20) => 240
    subj_defs = [
        ("MAR", "Marathi", 40),
        ("HIN", "Hindi", 40),
        ("ENG", "English", 40),
        ("MATH1", "Maths-1", 20),
        ("MATH2", "Maths-2", 20),
        ("SCI1", "Science-1", 20),
        ("SCI2", "Science-2", 20),
        ("HIST", "History", 20),
        ("GEOG", "Geography", 20),
    ]
    subjs = [Subject(subject_name=n, code=c) for c, n, _ in subj_defs]
    db.add_all([admin, cls_10a, ut1, *subjs])
    await db.flush()

    await db.execute(
        insert(class_subjects).values([{"class_id": cls_10a.id, "subject_id": s.id} for s in subjs])
    )
    stu1 = Student(roll_no="1", name="Stu 10-1", class_id=cls_10a.id)
    stu2 = Student(roll_no="2", name="Stu 10-2", class_id=cls_10a.id)
    db.add_all([stu1, stu2])

    unit_scale = await _create_percent_scale(
        db,
        "STD_9_10_UNIT_10",
        [
            ("A", 75, "Excellent", False),
            ("B", 60, "Very Good", False),
            ("C", 49, "Good", False),
            ("D", 35, "Average", False),
            ("E", 0, "Unsatisfactory", False),
        ],
    )
    scheme = ResultScheme(
        class_name="10",
        academic_year=acad_year,
        version=1,
        name="Std 10 Unit",
        status="ACTIVE",
        overall_scale_id=unit_scale.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.flush()

    se_ut1 = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=ut1.id,
        kind="DIRECT",
        display_order=1,
        is_final=True,
        show_pass_fail=False,
        grade_scale_id=unit_scale.id,
    )
    db.add(se_ut1)
    await db.flush()

    for idx, (s, (_c, _n, mx)) in enumerate(zip(subjs, subj_defs), start=1):
        db.add(SchemeSubject(scheme_id=scheme.id, subject_id=s.id, kind="SCORED", counts_in_total=True, counts_in_pass=True, display_order=idx))
        db.add(SchemeComponent(scheme_exam_id=se_ut1.id, subject_id=s.id, code="TOTAL", display_label="Total", max_marks=Decimal(mx), display_order=1))
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    try:
        # 19 + 24 + 14 + 12 + 12 + 10 + 13 + 10 + 9 = 123 / 240 = 51.25% -> C
        await _patch_total_marks(async_client, stu1.id, ut1.id, list(zip(subjs, [19, 24, 14, 12, 12, 10, 13, 10, 9])))
        # 31 + 37 + 30 + 19 + 20 + 19 + 19 + 16 + 19 = 210 / 240 = 87.5% -> A
        await _patch_total_marks(async_client, stu2.id, ut1.id, list(zip(subjs, [31, 37, 30, 19, 20, 19, 19, 16, 19])))

        grid = (await async_client.get(f"/api/v1/admin/results/class/{cls_10a.id}/exam/{ut1.id}")).json()
        by_roll = {s["roll_no"]: s for s in grid["students"]}
        assert by_roll["1"]["total_obtained"] == 123.0
        assert by_roll["1"]["total_max"] == 240.0
        assert by_roll["1"]["percentage"] == 51.25
        assert by_roll["1"]["grade"] == "C"
        assert by_roll["1"]["result_status"] is None

        assert by_roll["2"]["total_obtained"] == 210.0
        assert by_roll["2"]["total_max"] == 240.0
        assert by_roll["2"]["percentage"] == 87.5
        assert by_roll["2"]["grade"] == "A"
        assert by_roll["2"]["result_status"] is None
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_std5_unit_exam_120_no_subject_grades(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    acad_year = get_current_academic_year()
    admin = Teacher(
        teacher_id="ADM_U5",
        name="Admin U5",
        email="admu5@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    cls_5a = SchoolClass(class_name="5", division="A")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")

    # MAR(20), HIN(20), ENG(20), MATH(20), EVS I Sci(15) + Geo(10) = 25, EVS II(15) => 120
    subj_defs = [
        ("MAR", "Marathi", 20),
        ("HIN", "Hindi", 20),
        ("ENG", "English", 20),
        ("MATH", "Mathematics", 20),
        ("EVS1S", "EVS I Science", 15),
        ("EVS1G", "EVS I Geography", 10),
        ("EVS2", "EVS II", 15),
    ]
    subjs = [Subject(subject_name=n, code=c) for c, n, _ in subj_defs]
    db.add_all([admin, cls_5a, ut1, *subjs])
    await db.flush()

    await db.execute(
        insert(class_subjects).values([{"class_id": cls_5a.id, "subject_id": s.id} for s in subjs])
    )
    stu1 = Student(roll_no="1", name="Stu 5-1", class_id=cls_5a.id)
    db.add(stu1)

    a1_d = await _create_percent_scale(
        db,
        "STD_5_A1_D",
        [
            ("A1", 91, None, False),
            ("A2", 81, None, False),
            ("B1", 71, None, False),
            ("B2", 61, None, False),
            ("C1", 51, None, False),
            ("C2", 41, None, False),
            ("D", 0, None, False),
        ],
    )
    marks_scale = GradingScale(name="EVS_MARKS_IGNORE_UT", basis="MARKS")
    db.add(marks_scale)
    await db.flush()
    db.add(GradeBand(scale_id=marks_scale.id, grade="X", min_value=Decimal("0"), is_fail=False, sort_order=1))

    scheme = ResultScheme(
        class_name="5",
        academic_year=acad_year,
        version=1,
        name="Std 5 Unit",
        status="ACTIVE",
        overall_scale_id=a1_d.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.flush()

    se_ut1 = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=ut1.id,
        kind="DIRECT",
        display_order=1,
        is_final=True,
        show_pass_fail=False,
    )
    db.add(se_ut1)
    await db.flush()

    for idx, (s, (code, _n, mx)) in enumerate(zip(subjs, subj_defs), start=1):
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.id,
                kind="SCORED",
                counts_in_total=True,
                counts_in_pass=True,
                grade_scale_id=marks_scale.id if code == "EVS1S" else None,
                display_order=idx,
            )
        )
        db.add(SchemeComponent(scheme_exam_id=se_ut1.id, subject_id=s.id, code="TOTAL", display_label="Total", max_marks=Decimal(mx), display_order=1))
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    try:
        # 19 + 20 + 20 + 19 + 14 + 8 + 14 = 114 / 120 = 95% -> A1, no subject grades, no result status
        await _patch_total_marks(async_client, stu1.id, ut1.id, list(zip(subjs, [19, 20, 20, 19, 14, 8, 14])))

        grid = (await async_client.get(f"/api/v1/admin/results/class/{cls_5a.id}/exam/{ut1.id}")).json()
        st = grid["students"][0]
        assert st["total_obtained"] == 114.0
        assert st["total_max"] == 120.0
        assert st["percentage"] == 95.0
        assert st["grade"] == "A1"
        assert st["result_status"] is None
        assert all(sr["grade"] is None for sr in st["subjects"])
        assert all(sr["status"] is None for sr in st["subjects"])
    finally:
        app.dependency_overrides.pop(require_admin, None)
