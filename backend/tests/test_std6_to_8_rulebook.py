"""Tests for Std 6-8 rulebook configuration, slots, counts_in_pass, and AB/EX entry."""
from decimal import Decimal
import pytest
from sqlalchemy import insert, select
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
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache


async def _create_a1_d_scale(db: AsyncSession, name: str) -> GradingScale:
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


async def _seed_middle_school_env(
    db: AsyncSession,
    class_name: str,
    *,
    with_sanskrit_div_b: bool = False,
):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id=f"ADM_S{class_name}",
        name="Admin",
        email=f"adms{class_name}@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c_a = SchoolClass(class_name=class_name, division="A")
    classes_to_add = [c_a]
    c_b = None
    if with_sanskrit_div_b:
        c_b = SchoolClass(class_name=class_name, division="B")
        classes_to_add.append(c_b)

    mar = Subject(subject_name="Marathi", code="MAR")
    hin = Subject(subject_name="Hindi", code="HIN")
    eng = Subject(subject_name="English", code="ENG")
    math = Subject(subject_name="Mathematics", code="MATH")
    sci = Subject(subject_name="Science", code="SCI")
    soc = Subject(subject_name="Social Science", code="SOC")
    art = Subject(subject_name="Kalaa", code="KALAA")
    work = Subject(subject_name="Karyanubhav", code="KARY")
    pe = Subject(subject_name="Sharirik Shikshan", code="SHAR")

    all_subjs = [mar, hin, eng, math, sci, soc, art, work, pe]
    san = None
    if with_sanskrit_div_b:
        san = Subject(subject_name="Sanskrit", code="SAN")
        all_subjs.append(san)

    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, *classes_to_add, *all_subjs, sem2])
    await db.flush()

    div_a_subjs = [mar, hin, eng, math, sci, soc, art, work, pe]
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c_a.id, "subject_id": s.id} for s in div_a_subjs]
        )
    )
    if c_b is not None and san is not None:
        div_b_subjs = [mar, san, eng, math, sci, soc, art, work, pe]
        await db.execute(
            insert(class_subjects).values(
                [{"class_id": c_b.id, "subject_id": s.id} for s in div_b_subjs]
            )
        )

    s_a = Student(roll_no="1", name="Student A", class_id=c_a.id)
    db.add(s_a)
    s_b = None
    if c_b is not None:
        s_b = Student(roll_no="1", name="Student B", class_id=c_b.id)
        db.add(s_b)

    scale = await _create_a1_d_scale(db, f"STD{class_name}_A1_D")
    acad_year = get_current_academic_year()
    scheme = ResultScheme(
        class_name=class_name,
        academic_year=acad_year,
        version=1,
        name=f"Std {class_name} Active",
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

    main_list = [mar, hin, eng, math, sci, soc] + ([san] if san is not None else [])
    activity_list = [art, work, pe]

    order = 0
    for s in main_list:
        order += 1
        slot = "SECOND_LANG" if with_sanskrit_div_b and s in (hin, san) else None
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.id,
                kind="SCORED",
                slot_code=slot,
                counts_in_total=True,
                counts_in_pass=True,
                display_order=order,
            )
        )
        db.add_all(
            [
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="AKARIKH",
                    display_label="Akarik",
                    max_marks=Decimal("60"),
                    display_order=1,
                ),
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="ORAL",
                    display_label="Oral",
                    max_marks=Decimal("10"),
                    display_order=2,
                ),
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="WRITTEN",
                    display_label="Written",
                    max_marks=Decimal("30"),
                    display_order=3,
                ),
            ]
        )

    for s in activity_list:
        order += 1
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.id,
                kind="SCORED",
                counts_in_total=True,
                counts_in_pass=False,
                display_order=order,
            )
        )
        db.add(
            SchemeComponent(
                scheme_exam_id=se.id,
                subject_id=s.id,
                code="TOTAL",
                display_label="Total",
                max_marks=Decimal("100"),
                display_order=1,
            )
        )

    await db.commit()
    return {
        "admin": admin,
        "class_a": c_a,
        "class_b": c_b,
        "student_a": s_a,
        "student_b": s_b,
        "exam": sem2,
        "scheme": scheme,
        "subjects": {
            "MAR": mar,
            "HIN": hin,
            "SAN": san,
            "ENG": eng,
            "MATH": math,
            "SCI": sci,
            "SOC": soc,
            "KALAA": art,
            "KARY": work,
            "SHAR": pe,
        },
    }


@pytest.mark.asyncio
async def test_std6_full_example_and_counts_in_pass_rules(db: AsyncSession, async_client):
    env = await _seed_middle_school_env(db, "6")
    admin = env["admin"]
    c6 = env["class_a"]
    stu = env["student_a"]
    sem2 = env["exam"]
    s = env["subjects"]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Enter Std 6 student example marks via POST /admin/results/
        entries = [
            (s["MAR"].id, [("AKARIKH", 42), ("ORAL", 7), ("WRITTEN", 23)]),
            (s["HIN"].id, [("AKARIKH", 44), ("ORAL", 9), ("WRITTEN", 19)]),
            (s["ENG"].id, [("AKARIKH", 37), ("ORAL", 9), ("WRITTEN", 20)]),
            (s["MATH"].id, [("AKARIKH", 45), ("ORAL", 9), ("WRITTEN", 8)]),
            (s["SCI"].id, [("AKARIKH", 47), ("ORAL", 9), ("WRITTEN", 20)]),
            (s["SOC"].id, [("AKARIKH", 31), ("ORAL", 7), ("WRITTEN", 15)]),
            (s["KALAA"].id, [("TOTAL", 84)]),
            (s["KARY"].id, [("TOTAL", 92)]),
            (s["SHAR"].id, [("TOTAL", 96)]),
        ]
        save = await async_client.post(
            "/api/v1/admin/results/",
            json={
                "results": [
                    {
                        "student_id": stu.id,
                        "subject_id": subj_id,
                        "exam_type_id": sem2.id,
                        "components": [
                            {"component_code": code, "marks_obtained": val}
                            for code, val in comps
                        ],
                    }
                    for subj_id, comps in entries
                ]
            },
        )
        assert save.status_code == 201, save.text

        grid = await async_client.get(f"/api/v1/admin/results/class/{c6.id}/exam/{sem2.id}")
        assert grid.status_code == 200, grid.text
        st_out = grid.json()["students"][0]
        by_sid = {row["subject_id"]: row for row in st_out["subjects"]}

        assert [by_sid[s[k].id]["marks_obtained"] for k in ("MAR", "HIN", "ENG", "MATH", "SCI", "SOC")] == [
            72.0,
            72.0,
            66.0,
            62.0,
            76.0,
            53.0,
        ]
        assert [by_sid[s[k].id]["grade"] for k in ("MAR", "HIN", "ENG", "MATH", "SCI", "SOC")] == [
            "B1",
            "B1",
            "B2",
            "B2",
            "B1",
            "C1",
        ]
        assert [by_sid[s[k].id]["grade"] for k in ("KALAA", "KARY", "SHAR")] == [
            "A2",
            "A1",
            "A1",
        ]
        assert st_out["total_obtained"] == 673.0
        assert st_out["total_max"] == 900.0
        assert st_out["percentage"] == 74.78
        assert st_out["grade"] == "B1"
        assert st_out["result_status"] == "PASS"

        # Activity subject of 5 out of 100 counts in total and gets grade D, does NOT cause FAIL
        patch_art = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu.id,
                "subject_id": s["KALAA"].id,
                "exam_type_id": sem2.id,
                "component_code": "TOTAL",
                "marks_obtained": 5,
            },
        )
        assert patch_art.status_code == 200, patch_art.text
        assert patch_art.json()["grade"] == "D"
        assert patch_art.json()["status"] == "PASS"

        grid_art_low = await async_client.get(f"/api/v1/admin/results/class/{c6.id}/exam/{sem2.id}")
        st_art_low = grid_art_low.json()["students"][0]
        assert st_art_low["total_obtained"] == 594.0
        assert st_art_low["total_max"] == 900.0
        assert st_art_low["result_status"] == "PASS"

        # Main subject total of 34 gives FAIL (set Marathi = 20 + 4 + 10 = 34)
        for code, val in [("AKARIKH", 20), ("ORAL", 4), ("WRITTEN", 10)]:
            resp = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": s["MAR"].id,
                    "exam_type_id": sem2.id,
                    "component_code": code,
                    "marks_obtained": val,
                },
            )
            assert resp.status_code == 200
        assert resp.json()["marks_obtained"] == 34.0
        assert resp.json()["status"] == "FAIL"

        grid_fail = await async_client.get(f"/api/v1/admin/results/class/{c6.id}/exam/{sem2.id}")
        assert grid_fail.json()["students"][0]["result_status"] == "FAIL"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_std8_alternate_slot_division_resolution_and_validation(
    db: AsyncSession, async_client
):
    env = await _seed_middle_school_env(db, "8", with_sanskrit_div_b=True)
    admin = env["admin"]
    c8_b = env["class_b"]
    s_b = env["student_b"]
    sem2 = env["exam"]
    subjs = env["subjects"]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Enter Sanskrit + other 8 subjects (no Hindi) for student in Div B
        entries = [
            (subjs["MAR"].id, [("AKARIKH", 50), ("ORAL", 8), ("WRITTEN", 22)]),
            (subjs["SAN"].id, [("AKARIKH", 54), ("ORAL", 9), ("WRITTEN", 25)]),
            (subjs["ENG"].id, [("AKARIKH", 45), ("ORAL", 8), ("WRITTEN", 21)]),
            (subjs["MATH"].id, [("AKARIKH", 52), ("ORAL", 9), ("WRITTEN", 24)]),
            (subjs["SCI"].id, [("AKARIKH", 48), ("ORAL", 8), ("WRITTEN", 22)]),
            (subjs["SOC"].id, [("AKARIKH", 44), ("ORAL", 8), ("WRITTEN", 20)]),
            (subjs["KALAA"].id, [("TOTAL", 85)]),
            (subjs["KARY"].id, [("TOTAL", 88)]),
            (subjs["SHAR"].id, [("TOTAL", 90)]),
        ]
        save = await async_client.post(
            "/api/v1/admin/results/",
            json={
                "results": [
                    {
                        "student_id": s_b.id,
                        "subject_id": subj_id,
                        "exam_type_id": sem2.id,
                        "components": [
                            {"component_code": code, "marks_obtained": val}
                            for code, val in comps
                        ],
                    }
                    for subj_id, comps in entries
                ]
            },
        )
        assert save.status_code == 201, save.text

        grid_b = await async_client.get(f"/api/v1/admin/results/class/{c8_b.id}/exam/{sem2.id}")
        assert grid_b.status_code == 200, grid_b.text
        grid_subjs = [r["name"] for r in grid_b.json()["subjects"]]
        assert "Sanskrit" in grid_subjs
        assert "Hindi" not in grid_subjs
        st_b_out = grid_b.json()["students"][0]
        assert st_b_out["total_max"] == 900.0
        assert st_b_out["result_status"] == "PASS"

        # Creating a DRAFT copy for Std 8 defaults KALAA/KARY/SHAR counts_in_pass=False
        scale = await _create_a1_d_scale(db, "STD7_SYNC_TEST")
        await db.commit()
        draft = await async_client.post(
            "/api/v1/admin/result-schemes/",
            json={"class_name": "8", "academic_year": "2027-28", "overall_scale_id": scale.id},
        )
        assert draft.status_code == 201, draft.text
        draft_data = draft.json()
        ss_by_id = {ss["subject_id"]: ss for ss in draft_data["subjects"]}
        assert ss_by_id[subjs["KALAA"].id]["counts_in_pass"] is False
        assert ss_by_id[subjs["KARY"].id]["counts_in_pass"] is False
        assert ss_by_id[subjs["SHAR"].id]["counts_in_pass"] is False
        assert ss_by_id[subjs["MAR"].id]["counts_in_pass"] is True

        # Validation rejects slot subjects with unequal row totals
        await async_client.put(
            f"/api/v1/admin/result-schemes/{draft_data['id']}/exams",
            json={"exams": [{"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 1, "is_final": True}]},
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{draft_data['id']}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": subjs["HIN"].id,
                        "kind": "SCORED",
                        "slot_code": "SECOND_LANG",
                        "counts_in_total": True,
                        "counts_in_pass": True,
                        "display_order": 1,
                    },
                    {
                        "subject_id": subjs["SAN"].id,
                        "kind": "SCORED",
                        "slot_code": "SECOND_LANG",
                        "counts_in_total": True,
                        "counts_in_pass": True,
                        "display_order": 2,
                    },
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{draft_data['id']}/components",
            params={"exam_type_id": sem2.id},
            json={
                "components": [
                    {
                        "exam_type_id": sem2.id,
                        "subject_id": subjs["HIN"].id,
                        "code": "TOTAL",
                        "display_label": "Total",
                        "max_marks": 100,
                        "display_order": 1,
                    },
                    {
                        "exam_type_id": sem2.id,
                        "subject_id": subjs["SAN"].id,
                        "code": "TOTAL",
                        "display_label": "Total",
                        "max_marks": 80,
                        "display_order": 1,
                    },
                ]
            },
        )
        val_res = await async_client.post(
            f"/api/v1/admin/result-schemes/{draft_data['id']}/validate"
        )
        assert val_res.status_code == 200
        assert val_res.json()["valid"] is False
        assert any("SECOND_LANG" in e for e in val_res.json()["errors"])
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_absent_and_exempt_cell_patch_and_clear_with_number(
    db: AsyncSession, async_client
):
    env = await _seed_middle_school_env(db, "6")
    admin = env["admin"]
    c6 = env["class_a"]
    stu = env["student_a"]
    sem2 = env["exam"]
    sci = env["subjects"]["SCI"]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Science Akarik=47, Written=20, Oral=ABSENT -> total is 67 of 100
        for code, val in [("AKARIKH", 47), ("WRITTEN", 20)]:
            resp = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": sci.id,
                    "exam_type_id": sem2.id,
                    "component_code": code,
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert resp.status_code == 200

        ab_resp = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu.id,
                "subject_id": sci.id,
                "exam_type_id": sem2.id,
                "component_code": "ORAL",
                "marks_obtained": None,
                "mark_status": "ABSENT",
            },
        )
        assert ab_resp.status_code == 200, ab_resp.text
        ab_data = ab_resp.json()
        assert ab_data["marks_obtained"] == 67.0
        assert ab_data["total_marks"] == 100.0
        oral_ab = next(c for c in ab_data["components"] if c["component_code"] == "ORAL")
        assert oral_ab["mark_status"] == "ABSENT"
        assert oral_ab["marks_obtained"] is None

        # Class grid preserves AB mark_status when marks_obtained is None
        grid = await async_client.get(f"/api/v1/admin/results/class/{c6.id}/exam/{sem2.id}")
        assert grid.status_code == 200
        grid_sci = next(
            row
            for row in grid.json()["students"][0]["subjects"]
            if row["subject_id"] == sci.id
        )
        grid_oral = next(c for c in grid_sci["components"] if c["component_code"] == "ORAL")
        assert grid_oral["mark_status"] == "ABSENT"
        assert grid_oral["marks_obtained"] is None

        # EXEMPT removes Oral from both obtained marks and max marks (67 of 90)
        ex_resp = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu.id,
                "subject_id": sci.id,
                "exam_type_id": sem2.id,
                "component_code": "ORAL",
                "marks_obtained": None,
                "mark_status": "EXEMPT",
            },
        )
        assert ex_resp.status_code == 200, ex_resp.text
        assert ex_resp.json()["marks_obtained"] == 67.0
        assert ex_resp.json()["total_marks"] == 90.0

        # Typing a numeric mark clears the ABSENT/EXEMPT status
        num_resp = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu.id,
                "subject_id": sci.id,
                "exam_type_id": sem2.id,
                "component_code": "ORAL",
                "marks_obtained": 9,
                "mark_status": "ENTERED",
            },
        )
        assert num_resp.status_code == 200, num_resp.text
        assert num_resp.json()["marks_obtained"] == 76.0
        assert num_resp.json()["total_marks"] == 100.0
        oral_num = next(c for c in num_resp.json()["components"] if c["component_code"] == "ORAL")
        assert oral_num["mark_status"] == "ENTERED"
        assert oral_num["marks_obtained"] == 9.0
    finally:
        app.dependency_overrides.clear()
