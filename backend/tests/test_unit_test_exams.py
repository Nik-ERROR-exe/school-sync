"""Tests for Unit Test exams (Std 1-8), show_pass_fail, 'Not in this exam', export, and versioning."""
from decimal import Decimal
from io import BytesIO
import importlib.util
from pathlib import Path
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from openpyxl import load_workbook
import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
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
)
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.models.teacher_class import TeacherClass
from app.models.teacher_class_subject import TeacherClassSubject
from app.services.result_engine.scheme_loader import (
    invalidate_active_scheme_cache,
    is_unit_exam_type,
)


async def _create_scale(db: AsyncSession, name: str) -> GradingScale:
    scale = GradingScale(name=name, basis="PERCENT")
    db.add(scale)
    await db.flush()
    for idx, (g, mv) in enumerate(
        [("A1", 91), ("A2", 81), ("B1", 71), ("B2", 61), ("C1", 51), ("C2", 41), ("D", 0)],
        start=1,
    ):
        db.add(
            GradeBand(
                scale_id=scale.id,
                grade=g,
                min_value=Decimal(mv),
                is_fail=False,
                sort_order=idx,
            )
        )
    await db.flush()
    return scale


async def _setup_std_unit_and_sem_scheme(
    db: AsyncSession,
    *,
    class_name: str,
    main_defs: list[tuple[str, str, int]],
    activity_defs: list[tuple[str, str]],
    student_count: int = 1,
    include_unconfigured_slot_sanskrit: bool = False,
):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id=f"ADM_UT_{class_name}",
        name="Admin UT",
        email=f"admut{class_name}@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    teacher = Teacher(
        teacher_id=f"TCH_UT_{class_name}",
        name="Teacher UT",
        email=f"tchut{class_name}@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    cls_a = SchoolClass(class_name=class_name, division="A")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    ut2 = ExamType(name="Unit Test 2", category="UNIT")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")

    mains: list[Subject] = [Subject(subject_name=n, code=c) for c, n, _ in main_defs]
    activities: list[Subject] = [Subject(subject_name=n, code=c) for c, n in activity_defs]
    san = Subject(subject_name="Sanskrit", code="SAN") if include_unconfigured_slot_sanskrit else None

    db.add_all([admin, teacher, cls_a, ut1, ut2, sem2, *mains, *activities])
    if san is not None:
        db.add(san)
    await db.flush()

    div_subjs = [*mains, *activities]
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": cls_a.id, "subject_id": s.id} for s in div_subjs]
        )
    )

    students = [
        Student(roll_no=str(i), name=f"Student {i}", class_id=cls_a.id)
        for i in range(1, student_count + 1)
    ]
    db.add_all(students)
    db.add(TeacherClass(teacher_id=teacher.id, class_id=cls_a.id))
    # Assign teacher to first main subject and first activity subject (if any)
    db.add(TeacherClassSubject(teacher_id=teacher.id, class_id=cls_a.id, subject_id=mains[0].id))
    if activities:
        db.add(
            TeacherClassSubject(
                teacher_id=teacher.id, class_id=cls_a.id, subject_id=activities[0].id
            )
        )

    scale = await _create_scale(db, f"UT_SCALE_{class_name}")
    scheme = ResultScheme(
        class_name=class_name,
        academic_year=get_current_academic_year(),
        version=1,
        name=f"Std {class_name} Rulebook",
        status="ACTIVE",
        overall_scale_id=scale.id,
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
    )
    se_sem2 = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=sem2.id,
        kind="DIRECT",
        display_order=2,
        is_final=True,
        show_pass_fail=True,
    )
    db.add_all([se_ut1, se_sem2])
    await db.flush()

    order = 0
    for subj, (_code, _name, ut_max) in zip(mains, main_defs):
        order += 1
        slot = "SECOND_LANG" if include_unconfigured_slot_sanskrit and subj.code == "HIN" else None
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=subj.id,
                kind="SCORED",
                slot_code=slot,
                counts_in_total=True,
                counts_in_pass=True,
                display_order=order,
            )
        )
        db.add(
            SchemeComponent(
                scheme_exam_id=se_ut1.id,
                subject_id=subj.id,
                code="TOTAL",
                display_label="Total",
                max_marks=Decimal(ut_max),
                display_order=1,
            )
        )
        db.add(
            SchemeComponent(
                scheme_exam_id=se_sem2.id,
                subject_id=subj.id,
                code="TOTAL",
                display_label="Total",
                max_marks=Decimal("100"),
                display_order=1,
            )
        )

    if san is not None:
        order += 1
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=san.id,
                kind="SCORED",
                slot_code="SECOND_LANG",
                counts_in_total=True,
                counts_in_pass=True,
                display_order=order,
            )
        )
        db.add(
            SchemeComponent(
                scheme_exam_id=se_ut1.id,
                subject_id=san.id,
                code="TOTAL",
                display_label="Total",
                max_marks=Decimal("20"),
                display_order=1,
            )
        )
        db.add(
            SchemeComponent(
                scheme_exam_id=se_sem2.id,
                subject_id=san.id,
                code="TOTAL",
                display_label="Total",
                max_marks=Decimal("100"),
                display_order=1,
            )
        )

    for act in activities:
        order += 1
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=act.id,
                kind="SCORED",
                counts_in_total=True,
                counts_in_pass=False if class_name in {"6", "7", "8"} else True,
                display_order=order,
            )
        )
        # Activity subjects intentionally have NO parts in Unit Test 1, only in Semester 2
        db.add(
            SchemeComponent(
                scheme_exam_id=se_sem2.id,
                subject_id=act.id,
                code="TOTAL",
                display_label="Total",
                max_marks=Decimal("100"),
                display_order=1,
            )
        )

    await db.commit()
    return {
        "admin": admin,
        "teacher": teacher,
        "class": cls_a,
        "ut1": ut1,
        "ut2": ut2,
        "sem2": sem2,
        "scheme": scheme,
        "mains": mains,
        "activities": activities,
        "students": students,
    }


@pytest.mark.asyncio
async def test_std1_unit_test_no_pass_fail_ignored_activities_and_semester_still_fails(
    db: AsyncSession, async_client
):
    env = await _setup_std_unit_and_sem_scheme(
        db,
        class_name="1",
        main_defs=[("MAR", "Marathi", 10), ("ENG", "English", 10), ("MATH", "Mathematics", 10)],
        activity_defs=[
            ("KALAA", "Kalaa"),
            ("KARY", "Karyanubhav"),
            ("SHAR", "Sharirik Shikshan"),
        ],
        student_count=3,
    )
    admin = env["admin"]
    teacher = env["teacher"]
    cls = env["class"]
    ut1 = env["ut1"]
    sem2 = env["sem2"]
    mains = env["mains"]
    activities = env["activities"]
    s1, s2, s3 = env["students"]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        marks_cases = [
            (s1.id, [10, 10, 10]),
            (s2.id, [8, 9, 10]),
            (s3.id, [3, 6, 2]),
        ]
        for sid, vals in marks_cases:
            for subj, val in zip(mains, vals):
                resp = await async_client.patch(
                    "/api/v1/admin/results/cell",
                    json={
                        "student_id": sid,
                        "subject_id": subj.id,
                        "exam_type_id": ut1.id,
                        "component_code": "TOTAL",
                        "marks_obtained": val,
                    },
                )
                assert resp.status_code == 200, resp.text
                assert resp.json()["status"] is None

        grid = await async_client.get(f"/api/v1/admin/results/class/{cls.id}/exam/{ut1.id}")
        assert grid.status_code == 200, grid.text
        g_data = grid.json()
        assert g_data["show_pass_fail"] is False
        # Subjects with no parts in UT1 are ignored
        assert [s["name"] for s in g_data["subjects"]] == ["Marathi", "English", "Mathematics"]

        by_stu = {row["student_id"]: row for row in g_data["students"]}
        assert by_stu[s1.id]["total_obtained"] == 30.0
        assert by_stu[s1.id]["total_max"] == 30.0
        assert by_stu[s1.id]["percentage"] == 100.0
        assert by_stu[s1.id]["grade"] == "A1"
        assert by_stu[s1.id]["result_status"] is None
        assert by_stu[s1.id]["rank"] == 1

        assert by_stu[s2.id]["total_obtained"] == 27.0
        assert by_stu[s2.id]["percentage"] == 90.0
        assert by_stu[s2.id]["grade"] == "A2"
        assert by_stu[s2.id]["result_status"] is None
        assert by_stu[s2.id]["rank"] == 2

        assert by_stu[s3.id]["total_obtained"] == 11.0
        assert by_stu[s3.id]["percentage"] == 36.67
        assert by_stu[s3.id]["grade"] == "D"
        assert by_stu[s3.id]["result_status"] is None
        assert by_stu[s3.id]["rank"] == 3

        # Teacher unit exam endpoint only shows assigned subjects configured in UT1
        app.dependency_overrides[get_current_user] = lambda: teacher
        t_subjs = await async_client.get(
            f"/api/v1/teacher/subjects/by-class/{cls.id}",
            params={"exam_type_id": ut1.id},
        )
        assert t_subjs.status_code == 200
        assert [row["subject_name"] for row in t_subjs.json()] == ["Marathi"]

        t_grid = await async_client.get(f"/api/v1/teacher/results/class/{cls.id}/exam/{ut1.id}")
        assert t_grid.status_code == 200
        assert t_grid.json()["show_pass_fail"] is False
        assert [s["name"] for s in t_grid.json()["subjects"]] == ["Marathi"]

        # Excel export hides Result column when show_pass_fail=False
        app.dependency_overrides[get_current_user] = lambda: admin
        xl_ut = await async_client.get(
            "/api/v1/admin/results/export",
            params={"class_id": cls.id, "exam_type_id": ut1.id, "format": "excel"},
        )
        assert xl_ut.status_code == 200
        wb_ut = load_workbook(BytesIO(xl_ut.content))
        ws_ut = wb_ut.active
        headers_ut = [ws_ut.cell(row=3, column=c).value for c in range(1, ws_ut.max_column + 1)]
        assert "Result" not in headers_ut
        assert "Grade" in headers_ut

        # Semester 2 of the SAME rulebook still shows PASS/FAIL & Result column in export
        for subj, val in zip([*mains, *activities], [20, 80, 80, 80, 80, 80]):
            r_sem = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": s3.id,
                    "subject_id": subj.id,
                    "exam_type_id": sem2.id,
                    "component_code": "TOTAL",
                    "marks_obtained": val,
                },
            )
            assert r_sem.status_code == 200
        sem_grid = await async_client.get(f"/api/v1/admin/results/class/{cls.id}/exam/{sem2.id}")
        assert sem_grid.json()["show_pass_fail"] is True
        sem_s3 = next(row for row in sem_grid.json()["students"] if row["student_id"] == s3.id)
        assert sem_s3["result_status"] == "FAIL"

        xl_sem = await async_client.get(
            "/api/v1/admin/results/export",
            params={"class_id": cls.id, "exam_type_id": sem2.id, "format": "excel"},
        )
        ws_sem = load_workbook(BytesIO(xl_sem.content)).active
        headers_sem = [ws_sem.cell(row=3, column=c).value for c in range(1, ws_sem.max_column + 1)]
        assert "Result" in headers_sem
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "class_name,main_defs,marks_list,exp_total,exp_max,exp_pct,exp_grade,with_slot",
    [
        (
            "3",
            [
                ("MAR", "Marathi", 20),
                ("ENG", "English", 20),
                ("MATH", "Mathematics", 20),
                ("PRAB", "Parisar Abhayaas", 20),
            ],
            [9, 14, 10, 2],
            35.0,
            80.0,
            43.75,
            "C2",
            False,
        ),
        (
            "4",
            [
                ("MAR", "Marathi", 20),
                ("ENG", "English", 20),
                ("MATH", "Mathematics", 20),
                ("ASJ", "EVS", 20),
            ],
            [16, 8, 18, 17],
            59.0,
            80.0,
            73.75,
            "B1",
            False,
        ),
        (
            "6",
            [
                ("MAR", "Marathi", 20),
                ("HIN", "Hindi", 20),
                ("ENG", "English", 20),
                ("MATH", "Mathematics", 20),
                ("SCI", "Science", 20),
                ("SOC", "Social Science", 20),
            ],
            [15, 14, 8, 18, 18, 14],
            87.0,
            120.0,
            72.5,
            "B1",
            False,
        ),
        (
            "8",
            [
                ("MAR", "Marathi", 20),
                ("HIN", "Hindi", 20),
                ("ENG", "English", 20),
                ("MATH", "Mathematics", 20),
                ("SCI", "Science", 20),
                ("SOC", "Social Science", 20),
            ],
            [11, 13, 7, 8, 12, 9],
            60.0,
            120.0,
            50.0,
            "C2",
            True,
        ),
    ],
)
async def test_std3_4_6_8_unit_test_calculations(
    db: AsyncSession,
    async_client,
    class_name: str,
    main_defs: list[tuple[str, str, int]],
    marks_list: list[int],
    exp_total: float,
    exp_max: float,
    exp_pct: float,
    exp_grade: str,
    with_slot: bool,
):
    env = await _setup_std_unit_and_sem_scheme(
        db,
        class_name=class_name,
        main_defs=main_defs,
        activity_defs=[("KALAA", "Kalaa"), ("KARY", "Karyanubhav"), ("SHAR", "Sharirik")],
        include_unconfigured_slot_sanskrit=with_slot,
    )
    admin = env["admin"]
    cls = env["class"]
    ut1 = env["ut1"]
    stu = env["students"][0]
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        for subj, val in zip(env["mains"], marks_list):
            resp = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subj.id,
                    "exam_type_id": ut1.id,
                    "component_code": "TOTAL",
                    "marks_obtained": val,
                },
            )
            assert resp.status_code == 200

        grid = await async_client.get(f"/api/v1/admin/results/class/{cls.id}/exam/{ut1.id}")
        assert grid.status_code == 200, grid.text
        st_out = grid.json()["students"][0]
        assert st_out["total_obtained"] == exp_total
        assert st_out["total_max"] == exp_max
        assert st_out["percentage"] == exp_pct
        assert st_out["grade"] == exp_grade
        assert st_out["result_status"] is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_unconfigured_exam_keeps_not_configured_list_and_validation_rules(
    db: AsyncSession, async_client
):
    env = await _setup_std_unit_and_sem_scheme(
        db,
        class_name="2",
        main_defs=[("MAR", "Marathi", 10), ("ENG", "English", 10)],
        activity_defs=[("KALAA", "Kalaa")],
    )
    admin = env["admin"]
    cls = env["class"]
    ut1 = env["ut1"]
    ut2 = env["ut2"]
    sem2 = env["sem2"]
    scheme = env["scheme"]
    mar, eng = env["mains"]
    art = env["activities"][0]

    # Unit exam helper checks name first, category='UNIT' only when name unrecognized
    assert is_unit_exam_type("Unit Test 1", "SEMESTER") is True
    assert is_unit_exam_type("Semester 2", "UNIT") is False
    assert is_unit_exam_type("Custom Periodic", "UNIT") is True
    assert is_unit_exam_type("Annual", "SEMESTER") is False

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Unconfigured UT2 on active scheme (Add ut2 exam with 0 parts) still lists all class subjects
        se_ut2 = SchemeExam(
            scheme_id=scheme.id,
            exam_type_id=ut2.id,
            kind="DIRECT",
            display_order=3,
            is_final=False,
            show_pass_fail=False,
        )
        db.add(se_ut2)
        await db.commit()
        invalidate_active_scheme_cache(db)

        ut2_grid = await async_client.get(f"/api/v1/admin/results/class/{cls.id}/exam/{ut2.id}")
        assert ut2_grid.status_code == 200
        assert len(ut2_grid.json()["subjects"]) == 3

        # Creating Annual exam type via API sets category='SEMESTER'
        ann = await async_client.post(
            "/api/v1/admin/exam-types/",
            json={"name": "Annual", "weightage": 1.0, "category": "SEMESTER"},
        )
        assert ann.status_code == 201, ann.text
        assert ann.json()["category"] == "SEMESTER"

        # Validation: Kalaa has parts in Semester 2 but none in UT1 -> VALID with no UT missing-part error
        val_ok = await async_client.post(f"/api/v1/admin/result-schemes/{scheme.id}/validate")
        assert val_ok.status_code == 200
        assert val_ok.json()["valid"] is True
        assert not any("no parts configured" in w for w in val_ok.json()["warnings"])

        # Copy scheme to DRAFT and test:
        # (a) subject with no parts in Semester -> warning (still valid if it has parts in UT)
        # (b) subject with no parts in ANY exam -> error
        # (c) unit exam cannot be set as is_final
        copy_res = await async_client.post(f"/api/v1/admin/result-schemes/{scheme.id}/copy")
        assert copy_res.status_code == 201
        draft_id = copy_res.json()["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{draft_id}/components",
            params={"exam_type_id": sem2.id},
            json={
                "components": [
                    {
                        "exam_type_id": sem2.id,
                        "subject_id": mar.id,
                        "code": "TOTAL",
                        "display_label": "Total",
                        "max_marks": 100,
                        "display_order": 1,
                    },
                    # eng omitted from sem2 (has parts in UT1 -> warning only)
                    # art omitted from ALL exams -> error
                ]
            },
        )
        val_warn = await async_client.post(f"/api/v1/admin/result-schemes/{draft_id}/validate")
        assert val_warn.status_code == 200
        v_body = val_warn.json()
        assert v_body["valid"] is False
        assert any("Kalaa" in e and "any" in e for e in v_body["errors"])
        assert any("English" in w and sem2.name in w for w in v_body["warnings"])

        # Setting Unit Test as is_final is blocked
        bad_final = await async_client.put(
            f"/api/v1/admin/result-schemes/{draft_id}/final-result",
            json={"mode": "OTHER", "final_exam_type_id": ut1.id},
        )
        assert bad_final.status_code == 400
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_new_draft_version_with_unit_exams_preserves_saved_semester_results(
    db: AsyncSession, async_client
):
    # Create an active rulebook with only Semester 2, save Semester 2 marks,
    # then create v2 DRAFT adding Unit Test 1 -> copy to Unit Test 2 -> activate v2.
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id="ADM_V2",
        name="Admin V2",
        email="admv2@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c1 = SchoolClass(class_name="1", division="A")
    mar = Subject(subject_name="Marathi", code="MAR")
    art = Subject(subject_name="Kalaa", code="KALAA")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    ut2 = ExamType(name="Unit Test 2", category="UNIT")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, c1, mar, art, ut1, ut2, sem2])
    await db.flush()
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c1.id, "subject_id": mar.id}, {"class_id": c1.id, "subject_id": art.id}]
        )
    )
    stu = Student(roll_no="1", name="Stu V2", class_id=c1.id)
    db.add(stu)
    scale = await _create_scale(db, "V2_SCALE")
    v1 = ResultScheme(
        class_name="1",
        academic_year=get_current_academic_year(),
        version=1,
        name="Std 1 v1",
        status="ACTIVE",
        overall_scale_id=scale.id,
        pass_percent=Decimal("35"),
    )
    db.add(v1)
    await db.flush()
    se_sem2 = SchemeExam(
        scheme_id=v1.id, exam_type_id=sem2.id, kind="DIRECT", display_order=1, is_final=True
    )
    db.add(se_sem2)
    await db.flush()
    db.add_all(
        [
            SchemeSubject(scheme_id=v1.id, subject_id=mar.id, kind="SCORED", counts_in_total=True, counts_in_pass=True, display_order=1),
            SchemeSubject(scheme_id=v1.id, subject_id=art.id, kind="SCORED", counts_in_total=True, counts_in_pass=True, display_order=2),
            SchemeComponent(scheme_exam_id=se_sem2.id, subject_id=mar.id, code="TOTAL", display_label="Total", max_marks=Decimal("100"), display_order=1),
            SchemeComponent(scheme_exam_id=se_sem2.id, subject_id=art.id, code="TOTAL", display_label="Total", max_marks=Decimal("100"), display_order=1),
        ]
    )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Save Semester 2 results under v1
        for subj, val in [(mar, 82), (art, 90)]:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subj.id,
                    "exam_type_id": sem2.id,
                    "component_code": "TOTAL",
                    "marks_obtained": val,
                },
            )
            assert r.status_code == 200

        # Create v2 DRAFT from v1, enable UT1 + UT2 with show_pass_fail=False
        v2_res = await async_client.post(f"/api/v1/admin/result-schemes/{v1.id}/copy")
        assert v2_res.status_code == 201
        v2_id = v2_res.json()["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{v2_id}/exams",
            json={
                "exams": [
                    {"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 1, "is_final": True, "show_pass_fail": True},
                    {"exam_type_id": ut1.id, "kind": "DIRECT", "display_order": 2, "is_final": False, "show_pass_fail": False},
                    {"exam_type_id": ut2.id, "kind": "DIRECT", "display_order": 3, "is_final": False, "show_pass_fail": False},
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{v2_id}/components",
            params={"exam_type_id": ut1.id},
            json={
                "components": [
                    {
                        "exam_type_id": ut1.id,
                        "subject_id": mar.id,
                        "code": "TOTAL",
                        "display_label": "Total",
                        "max_marks": 10,
                        "display_order": 1,
                    }
                ]
            },
        )
        copied_ut2 = await async_client.post(
            f"/api/v1/admin/result-schemes/{v2_id}/components/copy-exam",
            json={"source_exam_type_id": ut1.id, "target_exam_type_id": ut2.id, "overwrite": True},
        )
        assert copied_ut2.status_code == 200
        ut2_payload = next(e for e in copied_ut2.json()["exams"] if e["exam_type_id"] == ut2.id)
        assert len(ut2_payload["components"]) == 1
        assert ut2_payload["components"][0]["subject_id"] == mar.id

        act = await async_client.post(f"/api/v1/admin/result-schemes/{v2_id}/activate")
        assert act.status_code == 200, act.text
        assert act.json()["status"] == "ACTIVE"

        # Verify saved Semester 2 results are intact under v2
        sem_grid = await async_client.get(f"/api/v1/admin/results/class/{c1.id}/exam/{sem2.id}")
        assert sem_grid.status_code == 200
        st_sem = sem_grid.json()["students"][0]
        assert st_sem["total_obtained"] == 172.0
        assert st_sem["total_max"] == 200.0
        assert st_sem["result_status"] == "PASS"

        # Verify UT2 is active with show_pass_fail=False and Kalaa ignored
        ut2_grid = await async_client.get(f"/api/v1/admin/results/class/{c1.id}/exam/{ut2.id}")
        assert ut2_grid.status_code == 200
        assert ut2_grid.json()["show_pass_fail"] is False
        assert [s["name"] for s in ut2_grid.json()["subjects"]] == ["Marathi"]
    finally:
        app.dependency_overrides.clear()


def test_migration_e_sqlite_inspector_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "mig_e.db"
    engine = create_engine(f"sqlite:///{db_file}")

    mig_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "add_exam_show_pass_fail.py"
    )
    spec = importlib.util.spec_from_file_location("add_exam_show_pass_fail", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE scheme_exams (id INTEGER PRIMARY KEY, is_final BOOLEAN NOT NULL)"))

        ctx = MigrationContext.configure(conn)
        op_obj = Operations(ctx)
        orig_op = mod.op
        mod.op = op_obj
        try:
            # 1. Missing column -> adds it
            mod.upgrade()
            cols = {c["name"] for c in sa.inspect(conn).get_columns("scheme_exams")}
            assert "show_pass_fail" in cols

            # 2. Already present column -> no-op without error
            mod.upgrade()
            cols_again = {c["name"] for c in sa.inspect(conn).get_columns("scheme_exams")}
            assert "show_pass_fail" in cols_again

            # 3. Downgrade drops column cleanly
            mod.downgrade()
            cols_after = {c["name"] for c in sa.inspect(conn).get_columns("scheme_exams")}
            assert "show_pass_fail" not in cols_after
        finally:
            mod.op = orig_op
    engine.dispose()



@pytest.mark.asyncio
async def test_show_pass_fail_persists_across_put_get_and_copy(
    db: AsyncSession, async_client
):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id="ADM_SPF",
        name="Admin SPF",
        email="admspf@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    ut2 = ExamType(name="Unit Test 2", category="UNIT")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, ut1, ut2, sem2])
    await db.flush()
    scale = await _create_scale(db, "SPF_SCALE")
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        create_res = await async_client.post(
            "/api/v1/admin/result-schemes/",
            json={"class_name": "6", "academic_year": "2026-27", "overall_scale_id": scale.id},
        )
        assert create_res.status_code == 201, create_res.text
        sid = create_res.json()["id"]

        put_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{sid}/exams",
            json={
                "exams": [
                    {"exam_type_id": ut1.id, "kind": "DIRECT", "display_order": 1, "is_final": False, "show_pass_fail": False},
                    {"exam_type_id": ut2.id, "kind": "DIRECT", "display_order": 2, "is_final": False, "show_pass_fail": False},
                    {"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 3, "is_final": True, "show_pass_fail": True},
                ]
            },
        )
        assert put_res.status_code == 200, put_res.text
        put_by_et = {e["exam_type_id"]: e["show_pass_fail"] for e in put_res.json()["exams"]}
        assert put_by_et == {ut1.id: False, ut2.id: False, sem2.id: True}

        get_res = await async_client.get(f"/api/v1/admin/result-schemes/{sid}")
        assert get_res.status_code == 200
        get_by_et = {e["exam_type_id"]: e["show_pass_fail"] for e in get_res.json()["exams"]}
        assert get_by_et == {ut1.id: False, ut2.id: False, sem2.id: True}

        # Toggle UT1 on then back off and copy -> preserves exact values
        copy_res = await async_client.post(f"/api/v1/admin/result-schemes/{sid}/copy")
        assert copy_res.status_code == 201
        copy_by_et = {e["exam_type_id"]: e["show_pass_fail"] for e in copy_res.json()["exams"]}
        assert copy_by_et == {ut1.id: False, ut2.id: False, sem2.id: True}
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_global_subject_order_std6_copy_recompute_and_explicit_move(
    db: AsyncSession, async_client
):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id="ADM_ORD6",
        name="Admin Ord6",
        email="admord6@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c6 = SchoolClass(class_name="6", division="A")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")

    # Seed subjects out of order (including an extra subject 'COMP' with lowest ID)
    comp_sub = Subject(subject_name="Computer", code="COMP")
    shar = Subject(subject_name="Sharirik Shikshan", code="SHAR")
    ssci = Subject(subject_name="Social Science", code="S-SCI")
    kary = Subject(subject_name="Karyanubhav", code="KARY")
    eng = Subject(subject_name="English", code="ENG")
    math = Subject(subject_name="Mathematics", code="MATH")
    kalaa = Subject(subject_name="Kalaa", code="KALAA")
    sci = Subject(subject_name="Science", code="SCI")
    hin = Subject(subject_name="Hindi", code="HIN")
    mar = Subject(subject_name="Marathi", code="MAR")

    std6_subjs = [mar, hin, eng, math, sci, ssci, kalaa, kary, shar]
    all_subjs = [comp_sub, shar, ssci, kary, eng, math, kalaa, sci, hin, mar]
    db.add_all([admin, c6, sem2, *all_subjs])
    await db.flush()
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c6.id, "subject_id": s.id} for s in std6_subjs]
        )
    )
    stu = Student(roll_no="1", name="Std6 Ord", class_id=c6.id)
    db.add(stu)
    scale = await _create_scale(db, "ORD6_SCALE")
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # 1. standard-subjects returns Std 6 in MAR, HIN, ENG, MATH, SCI, S-SCI, KALAA, KARY, SHAR
        std_resp = await async_client.get(
            "/api/v1/admin/result-schemes/standard-subjects",
            params={"class_name": "6"},
        )
        assert std_resp.status_code == 200
        assert [row["subject_name"] for row in std_resp.json()] == [
            "Marathi",
            "Hindi",
            "English",
            "Mathematics",
            "Science",
            "Social Science",
            "Kalaa",
            "Karyanubhav",
            "Sharirik Shikshan",
        ]

        # 2. Verify scrambled old display_order gets recomputed to global code order on POST /copy
        # Add COMP to class too so we verify COMP sorts AFTER Sharirik Shikshan (rest by ID)
        await db.execute(insert(class_subjects).values([{"class_id": c6.id, "subject_id": comp_sub.id}]))
        old_scheme = ResultScheme(
            class_name="6",
            academic_year=get_current_academic_year(),
            version=1,
            name="Old Order Scheme",
            status="DRAFT",
            overall_scale_id=scale.id,
            pass_percent=Decimal("35"),
        )
        db.add(old_scheme)
        await db.flush()
        db.add(
            SchemeExam(
                scheme_id=old_scheme.id, exam_type_id=sem2.id, kind="DIRECT", display_order=1, is_final=True
            )
        )
        # Store intentionally wrong display_order (alphabetical / reverse)
        for i, s in enumerate([shar, comp_sub, eng, mar, ssci, sci, hin, math, kalaa, kary], start=1):
            db.add(
                SchemeSubject(
                    scheme_id=old_scheme.id,
                    subject_id=s.id,
                    kind="SCORED",
                    counts_in_total=True,
                    counts_in_pass=True,
                    display_order=i,
                )
            )
        await db.commit()

        copied = await async_client.post(f"/api/v1/admin/result-schemes/{old_scheme.id}/copy")
        assert copied.status_code == 201, copied.text
        copied_id = copied.json()["id"]
        copied_sids = [ss["subject_id"] for ss in copied.json()["subjects"]]
        assert copied_sids == [s.id for s in [*std6_subjs, comp_sub]]

        # Configure parts on copied scheme, test explicit custom order stays after Up/Down move
        custom_order = [hin, mar, eng, math, sci, ssci, kalaa, kary, shar, comp_sub]
        await async_client.put(
            f"/api/v1/admin/result-schemes/{copied_id}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": s.id,
                        "kind": "SCORED",
                        "counts_in_total": True,
                        "counts_in_pass": True,
                        "display_order": idx,
                    }
                    for idx, s in enumerate(custom_order, start=1)
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{copied_id}/components",
            params={"exam_type_id": sem2.id},
            json={
                "components": [
                    {
                        "exam_type_id": sem2.id,
                        "subject_id": s.id,
                        "code": "TOTAL",
                        "display_label": "Total",
                        "max_marks": 100,
                        "display_order": 1,
                    }
                    for s in custom_order
                ]
            },
        )
        act = await async_client.post(f"/api/v1/admin/result-schemes/{copied_id}/activate")
        assert act.status_code == 200, act.text

        grid = await async_client.get(f"/api/v1/admin/results/class/{c6.id}/exam/{sem2.id}")
        assert grid.status_code == 200
        assert [row["name"] for row in grid.json()["subjects"]] == [
            s.subject_name for s in custom_order
        ]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_unit_test_tab_save_preserves_rulebook_subject_values(
    db: AsyncSession, async_client
):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id="ADM_UTPRES",
        name="Admin UTPres",
        email="admutpres@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c6 = SchoolClass(class_name="6", division="A")
    mar = Subject(subject_name="Marathi", code="MAR")
    art = Subject(subject_name="Kalaa", code="KALAA")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, c6, mar, art, ut1, sem2])
    await db.flush()
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c6.id, "subject_id": mar.id}, {"class_id": c6.id, "subject_id": art.id}]
        )
    )
    scale = await _create_scale(db, "UTPRES_SCALE")
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        sch = await async_client.post(
            "/api/v1/admin/result-schemes/",
            json={"class_name": "6", "academic_year": "2026-27", "overall_scale_id": scale.id},
        )
        sid = sch.json()["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{sid}/exams",
            json={
                "exams": [
                    {"exam_type_id": ut1.id, "kind": "DIRECT", "display_order": 1, "is_final": False, "show_pass_fail": False},
                    {"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 2, "is_final": True, "show_pass_fail": True},
                ]
            },
        )

        # Configure Semester 2 subject rules (Marathi pass_marks=35, counts_in_pass=True; Kalaa counts_in_total=True, counts_in_pass=False)
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sid}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": mar.id,
                        "kind": "SCORED",
                        "counts_in_total": True,
                        "counts_in_pass": True,
                        "pass_marks": 35,
                        "display_order": 1,
                    },
                    {
                        "subject_id": art.id,
                        "kind": "SCORED",
                        "counts_in_total": True,
                        "counts_in_pass": False,
                        "pass_marks": None,
                        "display_order": 2,
                    },
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sid}/components",
            params={"exam_type_id": sem2.id},
            json={
                "components": [
                    {"exam_type_id": sem2.id, "subject_id": mar.id, "code": "TOTAL", "display_label": "Total", "max_marks": 100, "display_order": 1},
                    {"exam_type_id": sem2.id, "subject_id": art.id, "code": "TOTAL", "display_label": "Total", "max_marks": 100, "display_order": 1},
                ]
            },
        )

        # Save Unit Test 1 tab (Marathi=10, Kalaa='Not in this exam' / 0 components)
        # preserving rulebook-level counts_in_total/counts_in_pass/pass_marks
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sid}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": mar.id,
                        "kind": "SCORED",
                        "counts_in_total": True,
                        "counts_in_pass": True,
                        "pass_marks": 35,
                        "display_order": 1,
                    },
                    {
                        "subject_id": art.id,
                        "kind": "SCORED",
                        "counts_in_total": True,
                        "counts_in_pass": False,
                        "pass_marks": None,
                        "display_order": 2,
                    },
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sid}/components",
            params={"exam_type_id": ut1.id},
            json={
                "components": [
                    {"exam_type_id": ut1.id, "subject_id": mar.id, "code": "TOTAL", "display_label": "Total", "max_marks": 10, "display_order": 1},
                ]
            },
        )

        # Validation passes even though Marathi pass_marks=35 > UT1 max=10 (since UT1 show_pass_fail=False)
        val_res = await async_client.post(f"/api/v1/admin/result-schemes/{sid}/validate")
        assert val_res.status_code == 200
        assert val_res.json()["valid"] is True, val_res.json()["errors"]

        # Reload scheme and verify rulebook subject rules for Semester are untouched
        reloaded = await async_client.get(f"/api/v1/admin/result-schemes/{sid}")
        assert reloaded.status_code == 200
        by_sid = {ss["subject_id"]: ss for ss in reloaded.json()["subjects"]}
        assert by_sid[mar.id]["counts_in_total"] is True
        assert by_sid[mar.id]["counts_in_pass"] is True
        assert float(by_sid[mar.id]["pass_marks"]) == 35.0
        assert by_sid[art.id]["counts_in_total"] is True
        assert by_sid[art.id]["counts_in_pass"] is False
    finally:
        app.dependency_overrides.clear()
