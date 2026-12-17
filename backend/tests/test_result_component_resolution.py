"""Tests for resolve_exam_components and rulebook-driven result entry/save."""
from decimal import Decimal
import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.core.date_utils import get_current_academic_year
from app.main import app
from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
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
from app.models.subject_exam_component import SubjectExamComponent
from app.models.teacher import Teacher
from app.models.teacher_class import TeacherClass
from app.models.teacher_class_subject import TeacherClassSubject


@pytest.mark.asyncio
async def test_std1_active_rulebook_save_calculate_and_validation(
    db: AsyncSession, async_client
):
    admin = Teacher(
        teacher_id="ADM_RB1",
        name="Admin",
        email="admrb1@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    teacher = Teacher(
        teacher_id="TCH_RB1",
        name="Teacher",
        email="tchrb1@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    c1 = SchoolClass(class_name="1", division="A")
    mar = Subject(subject_name="Marathi", code="MAR")
    eng = Subject(subject_name="English", code="ENG")
    math = Subject(subject_name="Mathematics", code="MATH")
    art = Subject(subject_name="Kalaa", code="KALAA")
    ws = Subject(subject_name="Karyanubhav", code="KARY")
    pe = Subject(subject_name="Sharirik Shikshan", code="SHAR")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, teacher, c1, mar, eng, math, art, ws, pe, sem2])
    await db.flush()

    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c1.id, "subject_id": s.id} for s in (mar, eng, math, art, ws, pe)]
        )
    )
    stu = Student(roll_no="1", name="Std1 Example", class_id=c1.id)
    db.add(stu)
    db.add(TeacherClass(teacher_id=teacher.id, class_id=c1.id))
    db.add(TeacherClassSubject(teacher_id=teacher.id, class_id=c1.id, subject_id=mar.id))

    # Active Std 1 rulebook ONLY (zero SubjectExamComponent legacy rows)
    scale = GradingScale(name="STD1_SAVE_SCALE", basis="PERCENT")
    db.add(scale)
    await db.flush()
    for idx, (g, mv) in enumerate(
        [
            ("A1", 91),
            ("A2", 81),
            ("B1", 71),
            ("B2", 61),
            ("C1", 51),
            ("C2", 41),
            ("D", 0),
        ],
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

    acad_year = get_current_academic_year()
    scheme = ResultScheme(
        class_name="1",
        academic_year=acad_year,
        version=1,
        name="Std 1 Active",
        status="ACTIVE",
        overall_scale_id=scale.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.flush()

    se = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=sem2.id,
        kind="DIRECT",
        display_order=1,
        is_final=True,
    )
    db.add(se)
    await db.flush()

    for idx, s in enumerate((mar, eng, math, art, ws, pe), start=1):
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.id,
                kind="SCORED",
                counts_in_total=True,
                counts_in_pass=True,
                display_order=idx,
            )
        )

    for s in (mar, eng, math):
        db.add_all(
            [
                SchemeComponent(scheme_exam_id=se.id, subject_id=s.id, code="AKARIKH", display_label="Akarik", max_marks=Decimal("70"), display_order=1),
                SchemeComponent(scheme_exam_id=se.id, subject_id=s.id, code="ORAL", display_label="Oral", max_marks=Decimal("10"), display_order=2),
                SchemeComponent(scheme_exam_id=se.id, subject_id=s.id, code="WRITTEN", display_label="Written", max_marks=Decimal("20"), display_order=3),
            ]
        )
    for s in (art, ws, pe):
        db.add_all(
            [
                SchemeComponent(scheme_exam_id=se.id, subject_id=s.id, code="PRACTICAL", display_label="Practical", max_marks=Decimal("50"), display_order=1),
                SchemeComponent(scheme_exam_id=se.id, subject_id=s.id, code="ACTIVITY", display_label="Activity", max_marks=Decimal("50"), display_order=2),
            ]
        )
    await db.commit()

    # Verify zero legacy rows
    legacy_cnt = (await db.execute(select(func.count(SubjectExamComponent.id)))).scalar_one()
    assert legacy_cnt == 0

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: teacher
    try:
        # Teacher entry subject list resolves active rulebook parts
        t_subjs = await async_client.get(
            f"/api/v1/teacher/subjects/by-class/{c1.id}",
            params={"exam_type_id": sem2.id},
        )
        assert t_subjs.status_code == 200, t_subjs.text
        assert len(t_subjs.json()) == 1
        assert t_subjs.json()[0]["needs_config"] is False
        assert [c["component_code"] for c in t_subjs.json()[0]["components"]] == [
            "AKARIKH",
            "ORAL",
            "WRITTEN",
        ]

        # Part above max is rejected with a readable message
        app.dependency_overrides[get_current_user] = lambda: admin
        bad_max = await async_client.post(
            "/api/v1/admin/results/",
            json={
                "results": [
                    {
                        "student_id": stu.id,
                        "subject_id": mar.id,
                        "exam_type_id": sem2.id,
                        "components": [{"component_code": "ORAL", "marks_obtained": 15}],
                    }
                ]
            },
        )
        assert bad_max.status_code == 400
        assert "exceeds configured max_marks" in bad_max.json()["detail"]["message"]

        # Unknown part code is rejected with a readable message
        bad_code = await async_client.post(
            "/api/v1/admin/results/",
            json={
                "results": [
                    {
                        "student_id": stu.id,
                        "subject_id": mar.id,
                        "exam_type_id": sem2.id,
                        "components": [{"component_code": "BOGUS", "marks_obtained": 5}],
                    }
                ]
            },
        )
        assert bad_code.status_code == 400
        assert "not configured" in bad_code.json()["detail"]["message"]

        # Save all 6 subjects via POST /admin/results/
        batch_payload = [
            {
                "student_id": stu.id,
                "subject_id": mar.id,
                "exam_type_id": sem2.id,
                "components": [
                    {"component_code": "AKARIKH", "marks_obtained": 70},
                    {"component_code": "ORAL", "marks_obtained": 9},
                    {"component_code": "WRITTEN", "marks_obtained": 20},
                ],
            },
            {
                "student_id": stu.id,
                "subject_id": eng.id,
                "exam_type_id": sem2.id,
                "components": [
                    {"component_code": "AKARIKH", "marks_obtained": 67},
                    {"component_code": "ORAL", "marks_obtained": 9},
                    {"component_code": "WRITTEN", "marks_obtained": 19},
                ],
            },
            {
                "student_id": stu.id,
                "subject_id": math.id,
                "exam_type_id": sem2.id,
                "components": [
                    {"component_code": "AKARIKH", "marks_obtained": 69},
                    {"component_code": "ORAL", "marks_obtained": 9},
                    {"component_code": "WRITTEN", "marks_obtained": 19},
                ],
            },
            {
                "student_id": stu.id,
                "subject_id": art.id,
                "exam_type_id": sem2.id,
                "components": [
                    {"component_code": "PRACTICAL", "marks_obtained": 47},
                    {"component_code": "ACTIVITY", "marks_obtained": 46},
                ],
            },
            {
                "student_id": stu.id,
                "subject_id": ws.id,
                "exam_type_id": sem2.id,
                "components": [
                    {"component_code": "PRACTICAL", "marks_obtained": 48},
                    {"component_code": "ACTIVITY", "marks_obtained": 50},
                ],
            },
            {
                "student_id": stu.id,
                "subject_id": pe.id,
                "exam_type_id": sem2.id,
                "components": [
                    {"component_code": "PRACTICAL", "marks_obtained": 45},
                    {"component_code": "ACTIVITY", "marks_obtained": 46},
                ],
            },
        ]
        save_res = await async_client.post("/api/v1/admin/results/", json={"results": batch_payload})
        assert save_res.status_code == 201, save_res.text
        created_rows = save_res.json()
        assert len(created_rows) == 6

        # Verify scheme_id and academic_year persisted on Result
        db_results = list((await db.scalars(select(Result))).all())
        assert len(db_results) == 6
        assert all(r.scheme_id == scheme.id for r in db_results)
        assert all(r.academic_year == acad_year for r in db_results)

        # Computed class result grid matches 573 / 600, 95.5%, A1, PASS
        grid = await async_client.get(f"/api/v1/admin/results/class/{c1.id}/exam/{sem2.id}")
        assert grid.status_code == 200, grid.text
        st_out = grid.json()["students"][0]
        assert st_out["total_obtained"] == 573.0
        assert st_out["total_max"] == 600.0
        assert st_out["percentage"] == 95.5
        assert st_out["grade"] == "A1"
        assert st_out["result_status"] == "PASS"

        # PUT /admin/results/{id} with mark_status works against active rulebook
        mar_result_id = next(r["id"] for r in created_rows if r["subject_id"] == mar.id)
        upd_res = await async_client.put(
            f"/api/v1/admin/results/{mar_result_id}",
            json={
                "components": [
                    {"component_code": "AKARIKH", "marks_obtained": 70, "mark_status": "ENTERED"},
                    {"component_code": "ORAL", "marks_obtained": None, "mark_status": "ABSENT"},
                    {"component_code": "WRITTEN", "marks_obtained": 20, "mark_status": "ENTERED"},
                ]
            },
        )
        assert upd_res.status_code == 200, upd_res.text
        db.expire_all()
        saved_rc = list(
            (
                await db.scalars(
                    select(ResultComponent).where(ResultComponent.result_id == mar_result_id)
                )
            ).all()
        )
        oral_rc = next(c for c in saved_rc if c.component_code == "ORAL")
        assert oral_rc.mark_status == "ABSENT"
        assert oral_rc.marks_obtained is None
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_legacy_only_standard_save_and_update_still_works(
    db: AsyncSession, async_client
):
    admin = Teacher(
        teacher_id="ADM_LEG",
        name="Admin",
        email="admleg@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c5 = SchoolClass(class_name="5", division="A")
    sci = Subject(subject_name="Science", code="SCI5")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    db.add_all([admin, c5, sci, ut1])
    await db.flush()

    await db.execute(insert(class_subjects).values([{"class_id": c5.id, "subject_id": sci.id}]))
    stu = Student(roll_no="1", name="Legacy Stu", class_id=c5.id)
    db.add(stu)
    db.add(
        SubjectExamComponent(
            class_name="5",
            subject_id=sci.id,
            exam_type_id=ut1.id,
            component_code="TOTAL",
            display_label="Total",
            max_marks=50.0,
            display_order=1,
        )
    )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        r_post = await async_client.post(
            "/api/v1/admin/results/",
            json={
                "results": [
                    {
                        "student_id": stu.id,
                        "subject_id": sci.id,
                        "exam_type_id": ut1.id,
                        "components": [{"component_code": "TOTAL", "marks_obtained": 40}],
                    }
                ]
            },
        )
        assert r_post.status_code == 201, r_post.text
        rid = r_post.json()[0]["id"]
        assert r_post.json()[0]["marks_obtained"] == 40.0

        r_put = await async_client.put(
            f"/api/v1/admin/results/{rid}",
            json={"components": [{"component_code": "TOTAL", "marks_obtained": 45}]},
        )
        assert r_put.status_code == 200, r_put.text
        assert r_put.json()["marks_obtained"] == 45.0
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)
