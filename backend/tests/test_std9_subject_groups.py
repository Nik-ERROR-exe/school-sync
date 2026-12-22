"""Tests for Std 9 subject groups, grade-only subjects, cell recompute, export, auth, and Migration D."""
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
from app.models.result import Result
from app.models.result_scheme import (
    GradeBand,
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeExamSource,
    SchemeSubject,
    SchemeSubjectGroup,
)
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.models.teacher_class import TeacherClass
from app.models.teacher_class_subject import TeacherClassSubject
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache


async def _create_std9_scales(db: AsyncSession):
    overall_scale = GradingScale(name="STD_9_TEST", basis="PERCENT")
    ws_scale = GradingScale(name="STD_9_WS_TEST", basis="MARKS")
    act_scale = GradingScale(name="STD_9_RSP_PE_TEST", basis="MARKS")
    db.add_all([overall_scale, ws_scale, act_scale])
    await db.flush()

    for idx, (g, mv, rmk, is_fail) in enumerate(
        [
            ("A", 75, "Excellent", False),
            ("B", 60, "Very Good", False),
            ("C", 50, "Good", False),
            ("D", 35, "Average", False),
            ("E", 0, "Unsatisfactory", True),
        ],
        start=1,
    ):
        db.add(
            GradeBand(
                scale_id=overall_scale.id,
                grade=g,
                min_value=Decimal(mv),
                remark=rmk,
                is_fail=is_fail,
                sort_order=idx,
            )
        )

    for idx, (g, mv) in enumerate([("A", 30), ("B", 23), ("C", 18), ("D", 0)], start=1):
        db.add(
            GradeBand(
                scale_id=ws_scale.id,
                grade=g,
                min_value=Decimal(mv),
                is_fail=False,
                sort_order=idx,
            )
        )

    for idx, (g, mv) in enumerate([("A", 60), ("B", 45), ("C", 35), ("D", 0)], start=1):
        db.add(
            GradeBand(
                scale_id=act_scale.id,
                grade=g,
                min_value=Decimal(mv),
                is_fail=False,
                sort_order=idx,
            )
        )

    await db.flush()
    return overall_scale, ws_scale, act_scale


async def _setup_std9_fixture(db: AsyncSession):
    invalidate_active_scheme_cache(db)
    acad_year = get_current_academic_year()

    admin = Teacher(
        teacher_id="ADM_9_01",
        name="Admin 9",
        email="admin9@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    maths_teacher = Teacher(
        teacher_id="TCH_MATH_9",
        name="Maths Teacher",
        email="maths9@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    hist_teacher = Teacher(
        teacher_id="TCH_HIST_9",
        name="History Teacher",
        email="hist9@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )

    cls_9a = SchoolClass(class_name="9", division="A")
    cls_9b = SchoolClass(class_name="9", division="B")

    sem1 = ExamType(name="Semester 1", category="SEMESTER")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    annual = ExamType(name="Annual", category="SEMESTER")

    mar = Subject(subject_name="Marathi", code="MAR")
    hin = Subject(subject_name="Hindi", code="HIN")
    san = Subject(subject_name="Sanskrit", code="SAN")
    eng = Subject(subject_name="English", code="ENG")
    math1 = Subject(subject_name="Maths-1", code="MATH1")
    math2 = Subject(subject_name="Maths-2", code="MATH2")
    sci1 = Subject(subject_name="Science-1", code="SCI1")
    sci2 = Subject(subject_name="Science-2", code="SCI2")
    hist = Subject(subject_name="History", code="HIST")
    geog = Subject(subject_name="Geography", code="GEOG")
    ws = Subject(subject_name="W.S.", code="WS")
    rsp = Subject(subject_name="R.S.P", code="RSP")
    pe = Subject(subject_name="P.E", code="PE")

    db.add_all([
        admin, maths_teacher, hist_teacher,
        cls_9a, cls_9b,
        sem1, sem2, annual,
        mar, hin, san, eng, math1, math2, sci1, sci2, hist, geog, ws, rsp, pe,
    ])
    await db.flush()

    common_subjs = [mar, eng, math1, math2, sci1, sci2, hist, geog, ws, rsp, pe]
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": cls_9a.id, "subject_id": s.id} for s in [*common_subjs, hin]]
            + [{"class_id": cls_9b.id, "subject_id": s.id} for s in [*common_subjs, san]]
        )
    )

    roll1 = Student(roll_no="1", name="Student 9A-1", class_id=cls_9a.id)
    roll2 = Student(roll_no="2", name="Student 9A-2", class_id=cls_9a.id)
    stu_9b = Student(roll_no="1", name="Student 9B-1", class_id=cls_9b.id)
    db.add_all([roll1, roll2, stu_9b])

    db.add_all([
        TeacherClass(teacher_id=maths_teacher.id, class_id=cls_9a.id),
        TeacherClassSubject(teacher_id=maths_teacher.id, class_id=cls_9a.id, subject_id=math1.id),
        TeacherClassSubject(teacher_id=maths_teacher.id, class_id=cls_9a.id, subject_id=math2.id),
        TeacherClass(teacher_id=hist_teacher.id, class_id=cls_9a.id),
        TeacherClassSubject(teacher_id=hist_teacher.id, class_id=cls_9a.id, subject_id=hist.id),
    ])

    overall_scale, ws_scale, act_scale = await _create_std9_scales(db)

    scheme = ResultScheme(
        class_name="9",
        academic_year=acad_year,
        version=1,
        name="Std 9 Rulebook",
        status="ACTIVE",
        overall_scale_id=overall_scale.id,
        pass_percent=Decimal("35"),
        percent_decimals=2,
        rounding_mode="HALF_UP",
        missing_source_policy="USE_AVAILABLE",
    )
    db.add(scheme)
    await db.flush()

    se_sem1 = SchemeExam(
        scheme_id=scheme.id, exam_type_id=sem1.id, kind="DIRECT", display_order=1, is_final=False, show_pass_fail=True
    )
    se_sem2 = SchemeExam(
        scheme_id=scheme.id, exam_type_id=sem2.id, kind="DIRECT", display_order=2, is_final=False, show_pass_fail=True
    )
    se_annual = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=annual.id,
        kind="DERIVED",
        display_order=3,
        method="AVERAGE_MARKS",
        subject_round_decimals=0,
        subject_round_mode="HALF_UP",
        is_final=True,
        show_pass_fail=True,
    )
    db.add_all([se_sem1, se_sem2, se_annual])
    await db.flush()

    db.add_all([
        SchemeExamSource(derived_exam_id=se_annual.id, source_exam_id=se_sem1.id),
        SchemeExamSource(derived_exam_id=se_annual.id, source_exam_id=se_sem2.id),
    ])

    grp_math = SchemeSubjectGroup(
        scheme_id=scheme.id, code="MATH", name_en="Mathematics", name_mr="गणित",
        counts_in_total=True, counts_in_pass=True, pass_marks=Decimal("35"), display_order=1
    )
    grp_sci = SchemeSubjectGroup(
        scheme_id=scheme.id, code="SCI", name_en="Science", name_mr="विज्ञान",
        counts_in_total=True, counts_in_pass=True, pass_marks=Decimal("35"), display_order=2
    )
    grp_ssci = SchemeSubjectGroup(
        scheme_id=scheme.id, code="S-SCI", name_en="Social Science", name_mr="सामाजिक शास्त्रे",
        counts_in_total=True, counts_in_pass=True, pass_marks=Decimal("35"), display_order=3
    )
    db.add_all([grp_math, grp_sci, grp_ssci])
    await db.flush()

    subj_specs = [
        (mar, "SCORED", None, True, True, Decimal("35"), None, None, [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        (hin, "SCORED", "SECOND_LANG", True, True, Decimal("35"), None, None, [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        (san, "SCORED", "SECOND_LANG", True, True, Decimal("35"), None, None, [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        (eng, "SCORED", None, True, True, Decimal("35"), None, None, [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        (math1, "SCORED", None, True, True, None, None, grp_math.id, [("ORAL", "Oral", 20), ("MATHS_I", "Maths-1", 40)]),
        (math2, "SCORED", None, True, True, None, None, grp_math.id, [("MATHS_II", "Maths-2", 40)]),
        (sci1, "SCORED", None, True, True, None, None, grp_sci.id, [("ORAL", "Oral", 20), ("SCI_I", "Science-1", 40)]),
        (sci2, "SCORED", None, True, True, None, None, grp_sci.id, [("SCI_II", "Science-2", 40)]),
        (hist, "SCORED", None, True, True, None, None, grp_ssci.id, [("ORAL_HIST", "Oral Hist", 10), ("HISTORY", "History", 40)]),
        (geog, "SCORED", None, True, True, None, None, grp_ssci.id, [("ORAL_GEO", "Oral Geo", 10), ("GEOGRAPHY", "Geography", 40)]),
        (ws, "GRADE_ONLY", None, False, False, None, ws_scale.id, None, [("TOTAL", "Total", 50)]),
        (rsp, "GRADE_ONLY", None, False, False, None, act_scale.id, None, [("TOTAL", "Total", 100)]),
        (pe, "GRADE_ONLY", None, False, False, None, act_scale.id, None, [("TOTAL", "Total", 100)]),
    ]

    for idx, (subj, kind, slot, c_tot, c_pass, p_marks, scale_id, grp_id, comps) in enumerate(subj_specs, start=1):
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=subj.id,
                kind=kind,
                slot_code=slot,
                counts_in_total=c_tot,
                counts_in_pass=c_pass,
                pass_marks=p_marks,
                grade_scale_id=scale_id,
                group_id=grp_id,
                display_order=idx,
            )
        )
        for se in (se_sem1, se_sem2):
            for c_idx, (c_code, c_lbl, c_max) in enumerate(comps, start=1):
                db.add(
                    SchemeComponent(
                        scheme_exam_id=se.id,
                        subject_id=subj.id,
                        code=c_code,
                        display_label=c_lbl,
                        max_marks=Decimal(c_max),
                        display_order=c_idx,
                    )
                )

    await db.commit()
    return {
        "admin": admin,
        "maths_teacher": maths_teacher,
        "hist_teacher": hist_teacher,
        "cls_9a": cls_9a,
        "cls_9b": cls_9b,
        "roll1": roll1,
        "roll2": roll2,
        "stu_9b": stu_9b,
        "sem1": sem1,
        "sem2": sem2,
        "annual": annual,
        "scheme": scheme,
        "groups": {"math": grp_math, "sci": grp_sci, "ssci": grp_ssci},
        "subjects": {
            "mar": mar, "hin": hin, "san": san, "eng": eng,
            "math1": math1, "math2": math2,
            "sci1": sci1, "sci2": sci2,
            "hist": hist, "geog": geog,
            "ws": ws, "rsp": rsp, "pe": pe,
        },
        "scales": {"overall": overall_scale, "ws": ws_scale, "act": act_scale},
    }


async def _patch_marks(client, student_id: int, exam_type_id: int, entries: list[tuple[Subject, str, object, str]]):
    last_resp = None
    for subj, code, val, m_status in entries:
        resp = await client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": student_id,
                "subject_id": subj.id,
                "exam_type_id": exam_type_id,
                "component_code": code,
                "marks_obtained": val,
                "mark_status": m_status,
            },
        )
        assert resp.status_code == 200, resp.text
        last_resp = resp.json()
    return last_resp


@pytest.mark.asyncio
async def test_std9_roll1_roll2_groups_and_cell_recompute(async_client, db: AsyncSession):
    env = await _setup_std9_fixture(db)
    app.dependency_overrides[require_admin] = lambda: env["admin"]
    try:
        subjs = env["subjects"]
        sem1_id = env["sem1"].id

        # 9A Roll 1 marks
        await _patch_marks(async_client, env["roll1"].id, sem1_id, [
            (subjs["mar"], "ORAL", 15, "ENTERED"),
            (subjs["mar"], "WRITTEN", 33, "ENTERED"),
            (subjs["hin"], "ORAL", 15, "ENTERED"),
            (subjs["hin"], "WRITTEN", 38, "ENTERED"),
            (subjs["eng"], "ORAL", 14, "ENTERED"),
            (subjs["eng"], "WRITTEN", 52, "ENTERED"),
            (subjs["math1"], "ORAL", 16, "ENTERED"),
            (subjs["math1"], "MATHS_I", 20, "ENTERED"),
        ])
        # Verify group_result returns live on cell save of Maths-2
        math2_resp = await _patch_marks(async_client, env["roll1"].id, sem1_id, [
            (subjs["math2"], "MATHS_II", 14, "ENTERED"),
        ])
        assert math2_resp["group_result"] is not None
        assert math2_resp["group_result"]["code"] == "MATH"
        assert math2_resp["group_result"]["marks_obtained"] == 50.0
        assert math2_resp["group_result"]["total_marks"] == 100.0
        assert math2_resp["group_result"]["grade"] == "C"
        assert math2_resp["group_result"]["status"] == "PASS"

        await _patch_marks(async_client, env["roll1"].id, sem1_id, [
            (subjs["sci1"], "ORAL", 14, "ENTERED"),
            (subjs["sci1"], "SCI_I", 33, "ENTERED"),
            (subjs["sci2"], "SCI_II", 22, "ENTERED"),
            (subjs["hist"], "ORAL_HIST", 8, "ENTERED"),
            (subjs["hist"], "HISTORY", 27, "ENTERED"),
            (subjs["geog"], "ORAL_GEO", 5, "ENTERED"),
            (subjs["geog"], "GEOGRAPHY", 20, "ENTERED"),
            (subjs["ws"], "TOTAL", 36, "ENTERED"),
            (subjs["rsp"], "TOTAL", 74, "ENTERED"),
            (subjs["pe"], "TOTAL", 88, "ENTERED"),
        ])

        # 9A Roll 2 marks
        await _patch_marks(async_client, env["roll2"].id, sem1_id, [
            (subjs["mar"], "ORAL", 15, "ENTERED"),
            (subjs["mar"], "WRITTEN", 32, "ENTERED"),
            (subjs["hin"], "ORAL", 15, "ENTERED"),
            (subjs["hin"], "WRITTEN", 35, "ENTERED"),
            (subjs["eng"], "ORAL", 14, "ENTERED"),
            (subjs["eng"], "WRITTEN", 45, "ENTERED"),
            (subjs["math1"], "ORAL", 18, "ENTERED"),
            (subjs["math1"], "MATHS_I", 15, "ENTERED"),
            (subjs["math2"], "MATHS_II", 12, "ENTERED"),
            (subjs["sci1"], "ORAL", 12, "ENTERED"),
            (subjs["sci1"], "SCI_I", 20, "ENTERED"),
            (subjs["sci2"], "SCI_II", 21, "ENTERED"),
            (subjs["hist"], "ORAL_HIST", 8, "ENTERED"),
            (subjs["hist"], "HISTORY", 28, "ENTERED"),
            (subjs["geog"], "ORAL_GEO", 5, "ENTERED"),
            (subjs["geog"], "GEOGRAPHY", 20, "ENTERED"),
            (subjs["ws"], "TOTAL", 36, "ENTERED"),
            (subjs["rsp"], "TOTAL", 65, "ENTERED"),
            (subjs["pe"], "TOTAL", 88, "ENTERED"),
        ])

        grid_res = await async_client.get(f"/api/v1/admin/results/class/{env['cls_9a'].id}/exam/{sem1_id}")
        assert grid_res.status_code == 200
        grid = grid_res.json()

        # Subject order check: single mains (MAR, HIN, ENG) -> groups (MATH1,MATH2, SCI1,SCI2, HIST,GEOG) -> grade-only last (WS, RSP, PE)
        returned_subj_names = [s["name"] for s in grid["subjects"]]
        assert returned_subj_names.index("Marathi") < returned_subj_names.index("Maths-1")
        assert returned_subj_names.index("Maths-2") < returned_subj_names.index("W.S.")
        assert returned_subj_names[-3:] == ["W.S.", "R.S.P", "P.E"]
        assert [g["code"] for g in grid["groups"]] == ["MATH", "SCI", "S-SCI"]

        by_roll = {st["roll_no"]: st for st in grid["students"]}

        r1 = by_roll["1"]
        r1_subj = {s["subject_name"]: s for s in r1["subjects"]}
        assert r1_subj["Marathi"]["marks_obtained"] == 48.0
        assert r1_subj["Hindi"]["marks_obtained"] == 53.0
        assert r1_subj["English"]["marks_obtained"] == 66.0
        assert r1["group_results"][str(env["groups"]["math"].id)]["marks_obtained"] == 50.0
        assert r1["group_results"][str(env["groups"]["sci"].id)]["marks_obtained"] == 69.0
        assert r1["group_results"][str(env["groups"]["ssci"].id)]["marks_obtained"] == 60.0
        assert r1_subj["W.S."]["grade"] == "A"
        assert r1_subj["R.S.P"]["grade"] == "A"
        assert r1_subj["P.E"]["grade"] == "A"
        assert r1["total_obtained"] == 346.0
        assert r1["total_max"] == 600.0
        assert r1["percentage"] == 57.67
        assert r1["grade"] == "C"
        assert r1["result_status"] == "PASS"

        r2 = by_roll["2"]
        assert r2["total_obtained"] == 315.0
        assert r2["total_max"] == 600.0
        assert r2["percentage"] == 52.5
        assert r2["grade"] == "C"
        assert r2["result_status"] == "PASS"

        # Excel export check
        exp_res = await async_client.get(
            f"/api/v1/admin/results/export?class_id={env['cls_9a'].id}&exam_type_id={sem1_id}&format=excel"
        )
        assert exp_res.status_code == 200
        wb = load_workbook(BytesIO(exp_res.content))
        ws_sheet = wb.active
        top_headers = [ws_sheet.cell(row=3, column=c).value for c in range(1, ws_sheet.max_column + 1)]
        assert "Mathematics" in top_headers
        assert "Science" in top_headers
        assert "Social Science" in top_headers
        assert "W.S." in top_headers
        assert "P.E" in top_headers
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_std9_group_fail_34_absent_oral_and_annual_rounding(async_client, db: AsyncSession):
    env = await _setup_std9_fixture(db)
    app.dependency_overrides[require_admin] = lambda: env["admin"]
    try:
        subjs = env["subjects"]
        sem1_id = env["sem1"].id
        sem2_id = env["sem2"].id
        ann_id = env["annual"].id

        # Sem 1 on Roll 1: Maths = 34 (10 + 14 + 10 -> FAIL), Science-1 oral ABSENT + 33 + 22 = 55 (PASS)
        await _patch_marks(async_client, env["roll1"].id, sem1_id, [
            (subjs["mar"], "ORAL", 15, "ENTERED"),
            (subjs["mar"], "WRITTEN", 35, "ENTERED"),
            (subjs["hin"], "ORAL", 10, "ENTERED"),
            (subjs["hin"], "WRITTEN", 27, "ENTERED"),
            (subjs["eng"], "ORAL", 15, "ENTERED"),
            (subjs["eng"], "WRITTEN", 45, "ENTERED"),
            (subjs["math1"], "ORAL", 10, "ENTERED"),
            (subjs["math1"], "MATHS_I", 14, "ENTERED"),
            (subjs["math2"], "MATHS_II", 10, "ENTERED"),
            (subjs["sci1"], "ORAL", None, "ABSENT"),
            (subjs["sci1"], "SCI_I", 33, "ENTERED"),
            (subjs["sci2"], "SCI_II", 22, "ENTERED"),
            (subjs["hist"], "ORAL_HIST", 8, "ENTERED"),
            (subjs["hist"], "HISTORY", 27, "ENTERED"),
            (subjs["geog"], "ORAL_GEO", 5, "ENTERED"),
            (subjs["geog"], "GEOGRAPHY", 20, "ENTERED"),
        ])

        sem1_grid = (await async_client.get(f"/api/v1/admin/results/class/{env['cls_9a'].id}/exam/{sem1_id}")).json()
        r1_sem1 = next(st for st in sem1_grid["students"] if st["roll_no"] == "1")
        assert r1_sem1["group_results"][str(env["groups"]["math"].id)]["marks_obtained"] == 34.0
        assert r1_sem1["group_results"][str(env["groups"]["math"].id)]["status"] == "FAIL"
        assert r1_sem1["group_results"][str(env["groups"]["sci"].id)]["marks_obtained"] == 55.0
        assert r1_sem1["group_results"][str(env["groups"]["sci"].id)]["status"] == "PASS"
        assert r1_sem1["result_status"] == "FAIL"

        # Annual rounding test on Roll 2: Sem1 (Hindi 37, Maths grp 45) & Sem2 (Hindi 48, Maths grp 46)
        await _patch_marks(async_client, env["roll2"].id, sem1_id, [
            (subjs["mar"], "ORAL", 15, "ENTERED"),
            (subjs["mar"], "WRITTEN", 35, "ENTERED"),
            (subjs["hin"], "ORAL", 10, "ENTERED"),
            (subjs["hin"], "WRITTEN", 27, "ENTERED"),
            (subjs["eng"], "ORAL", 15, "ENTERED"),
            (subjs["eng"], "WRITTEN", 45, "ENTERED"),
            (subjs["math1"], "ORAL", 18, "ENTERED"),
            (subjs["math1"], "MATHS_I", 15, "ENTERED"),
            (subjs["math2"], "MATHS_II", 12, "ENTERED"),
            (subjs["sci1"], "ORAL", 15, "ENTERED"),
            (subjs["sci1"], "SCI_I", 25, "ENTERED"),
            (subjs["sci2"], "SCI_II", 25, "ENTERED"),
            (subjs["hist"], "ORAL_HIST", 8, "ENTERED"),
            (subjs["hist"], "HISTORY", 27, "ENTERED"),
            (subjs["geog"], "ORAL_GEO", 5, "ENTERED"),
            (subjs["geog"], "GEOGRAPHY", 20, "ENTERED"),
        ])
        await _patch_marks(async_client, env["roll2"].id, sem2_id, [
            (subjs["mar"], "ORAL", 15, "ENTERED"),
            (subjs["mar"], "WRITTEN", 35, "ENTERED"),
            (subjs["hin"], "ORAL", 15, "ENTERED"),
            (subjs["hin"], "WRITTEN", 33, "ENTERED"),
            (subjs["eng"], "ORAL", 15, "ENTERED"),
            (subjs["eng"], "WRITTEN", 45, "ENTERED"),
            (subjs["math1"], "ORAL", 18, "ENTERED"),
            (subjs["math1"], "MATHS_I", 16, "ENTERED"),
            (subjs["math2"], "MATHS_II", 12, "ENTERED"),
            (subjs["sci1"], "ORAL", 15, "ENTERED"),
            (subjs["sci1"], "SCI_I", 25, "ENTERED"),
            (subjs["sci2"], "SCI_II", 25, "ENTERED"),
            (subjs["hist"], "ORAL_HIST", 8, "ENTERED"),
            (subjs["hist"], "HISTORY", 27, "ENTERED"),
            (subjs["geog"], "ORAL_GEO", 5, "ENTERED"),
            (subjs["geog"], "GEOGRAPHY", 20, "ENTERED"),
        ])

        ann_grid = (await async_client.get(f"/api/v1/admin/results/class/{env['cls_9a'].id}/exam/{ann_id}")).json()
        r2_ann = next(st for st in ann_grid["students"] if st["roll_no"] == "2")
        r2_ann_subj = {s["subject_name"]: s for s in r2_ann["subjects"]}
        assert r2_ann_subj["Hindi"]["marks_obtained"] == 43.0
        assert r2_ann["group_results"][str(env["groups"]["math"].id)]["marks_obtained"] == 46.0
        assert r2_ann["result_status"] == "PASS"

        # 9B Sanskrit division slot counts Sanskrit only, max 600
        await _patch_marks(async_client, env["stu_9b"].id, sem1_id, [
            (subjs["mar"], "ORAL", 15, "ENTERED"),
            (subjs["mar"], "WRITTEN", 35, "ENTERED"),
            (subjs["san"], "ORAL", 16, "ENTERED"),
            (subjs["san"], "WRITTEN", 44, "ENTERED"),
            (subjs["eng"], "ORAL", 15, "ENTERED"),
            (subjs["eng"], "WRITTEN", 45, "ENTERED"),
            (subjs["math1"], "ORAL", 15, "ENTERED"),
            (subjs["math1"], "MATHS_I", 25, "ENTERED"),
            (subjs["math2"], "MATHS_II", 20, "ENTERED"),
            (subjs["sci1"], "ORAL", 15, "ENTERED"),
            (subjs["sci1"], "SCI_I", 25, "ENTERED"),
            (subjs["sci2"], "SCI_II", 20, "ENTERED"),
            (subjs["hist"], "ORAL_HIST", 8, "ENTERED"),
            (subjs["hist"], "HISTORY", 27, "ENTERED"),
            (subjs["geog"], "ORAL_GEO", 5, "ENTERED"),
            (subjs["geog"], "GEOGRAPHY", 20, "ENTERED"),
        ])
        grid_9b = (await async_client.get(f"/api/v1/admin/results/class/{env['cls_9b'].id}/exam/{sem1_id}")).json()
        st_9b = grid_9b["students"][0]
        assert st_9b["total_max"] == 600.0
        assert st_9b["total_obtained"] == 350.0
        assert st_9b["result_status"] == "PASS"
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_std9_teacher_permissions_on_group_members(async_client, db: AsyncSession):
    env = await _setup_std9_fixture(db)
    subjs = env["subjects"]
    sem1_id = env["sem1"].id
    cls_9a_id = env["cls_9a"].id

    # Maths teacher sees both Maths-1 & Maths-2 and can patch both
    app.dependency_overrides[get_current_user] = lambda: env["maths_teacher"]
    try:
        sub_res = await async_client.get(f"/api/v1/teacher/subjects/by-class/{cls_9a_id}?exam_type_id={sem1_id}")
        assert sub_res.status_code == 200
        names = [s["subject_name"] for s in sub_res.json()]
        assert "Maths-1" in names and "Maths-2" in names

        p1 = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": env["roll1"].id,
                "subject_id": subjs["math1"].id,
                "exam_type_id": sem1_id,
                "component_code": "ORAL",
                "marks_obtained": 16,
                "mark_status": "ENTERED",
            },
        )
        assert p1.status_code == 200

        p2 = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": env["roll1"].id,
                "subject_id": subjs["math2"].id,
                "exam_type_id": sem1_id,
                "component_code": "MATHS_II",
                "marks_obtained": 25,
                "mark_status": "ENTERED",
            },
        )
        assert p2.status_code == 200
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    # History-only teacher gets 403 on Geography cell
    app.dependency_overrides[get_current_user] = lambda: env["hist_teacher"]
    try:
        ok_hist = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": env["roll1"].id,
                "subject_id": subjs["hist"].id,
                "exam_type_id": sem1_id,
                "component_code": "ORAL_HIST",
                "marks_obtained": 8,
                "mark_status": "ENTERED",
            },
        )
        assert ok_hist.status_code == 200

        denied_geog = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": env["roll1"].id,
                "subject_id": subjs["geog"].id,
                "exam_type_id": sem1_id,
                "component_code": "GEOGRAPHY",
                "marks_obtained": 20,
                "mark_status": "ENTERED",
            },
        )
        assert denied_geog.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_std9_draft_group_crud_validation_copy_and_remove_subject(async_client, db: AsyncSession):
    env = await _setup_std9_fixture(db)
    app.dependency_overrides[require_admin] = lambda: env["admin"]
    try:
        # Copy active Std 9 scheme to a new DRAFT -> clones groups cleanly
        copy_res = await async_client.post(
            f"/api/v1/admin/result-schemes/{env['scheme'].id}/copy",
            json={"target_class_name": "9", "target_academic_year": env["scheme"].academic_year},
        )
        assert copy_res.status_code == 201, copy_res.text
        draft = copy_res.json()
        assert len(draft["groups"]) == 3
        draft_id = draft["id"]
        math_grp = next(g for g in draft["groups"] if g["code"] == "MATH")

        # Cannot create group with subject already in another group
        dup_grp = await async_client.post(
            f"/api/v1/admin/result-schemes/{draft_id}/groups",
            json={
                "code": "BAD_GRP",
                "name_en": "Bad",
                "member_subject_ids": [env["subjects"]["math1"].id, env["subjects"]["eng"].id],
            },
        )
        assert dup_grp.status_code == 400

        # Cannot validate group with < 2 members
        upd_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{draft_id}/groups/{math_grp['id']}",
            json={"member_subject_ids": [env["subjects"]["math1"].id]},
        )
        assert upd_res.status_code == 200
        val_res = await async_client.post(f"/api/v1/admin/result-schemes/{draft_id}/validate")
        assert val_res.status_code == 200
        assert val_res.json()["valid"] is False
        assert any("at least 2 member subjects" in e for e in val_res.json()["errors"])

        # Remove unassigned subject: add an unassigned extra subject with a saved Result row, remove from DRAFT, Result remains
        extra = Subject(subject_name="Old Drawing", code="ODRAW")
        db.add(extra)
        await db.flush()
        db.add(SchemeSubject(scheme_id=draft_id, subject_id=extra.id, kind="SCORED", counts_in_total=True, counts_in_pass=True))
        saved_res = Result(
            student_id=env["roll1"].id,
            subject_id=extra.id,
            exam_type_id=env["sem1"].id,
            class_id=env["cls_9a"].id,
            marks_obtained=Decimal("40"),
            total_marks=Decimal("50"),
            status="submitted",
            submitted_by_id=env["admin"].id,
        )
        db.add(saved_res)
        await db.commit()

        # Cannot remove assigned subject (Marathi)
        cant_rem = await async_client.delete(
            f"/api/v1/admin/result-schemes/{draft_id}/subjects/{env['subjects']['mar'].id}"
        )
        assert cant_rem.status_code == 400

        # Can remove unassigned subject (Old Drawing)
        rem_res = await async_client.delete(f"/api/v1/admin/result-schemes/{draft_id}/subjects/{extra.id}")
        assert rem_res.status_code == 200
        assert all(s["subject_id"] != extra.id for s in rem_res.json()["subjects"])
        still_there = await db.scalar(select(Result).where(Result.id == saved_res.id))
        assert still_there is not None
    finally:
        app.dependency_overrides.pop(require_admin, None)


def test_migration_d_subject_groups_sqlite_upgrade_downgrade():
    mig_path = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "add_scheme_subject_groups.py"
    )
    spec = importlib.util.spec_from_file_location("mig_add_scheme_subject_groups", mig_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert len(mod.revision) <= 32
    assert mod.down_revision in {"add_exam_show_pass_fail", "add_task_delegations"}

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE result_schemes (id INTEGER PRIMARY KEY)"))
        conn.execute(
            sa.text(
                "CREATE TABLE scheme_subjects (id INTEGER PRIMARY KEY, scheme_id INTEGER NOT NULL)"
            )
        )
        ctx = MigrationContext.configure(conn)
        mod.op = Operations(ctx)
        mod.upgrade()

        insp = sa.inspect(conn)
        assert "scheme_subject_groups" in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("scheme_subjects")}
        assert "group_id" in cols

        # Idempotent re-run when objects already exist
        mod.upgrade()

        # Working downgrade
        mod.downgrade()
        insp2 = sa.inspect(conn)
        assert "scheme_subject_groups" not in insp2.get_table_names()
        cols2 = {c["name"] for c in insp2.get_columns("scheme_subjects")}
        assert "group_id" not in cols2


@pytest.mark.asyncio
async def test_scored_subject_with_marks_scale_evs1(async_client, db: AsyncSession):
    """A SCORED subject with a MARKS-basis grade_scale_id gets its grade from marks, not overall percent."""
    invalidate_active_scheme_cache(db)
    acad_year = get_current_academic_year()

    admin = Teacher(
        teacher_id="ADM_EVS_MS",
        name="Admin EVS",
        email="admevs@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    cls_5a = SchoolClass(class_name="5", division="A")
    sem1 = ExamType(name="Semester 1", category="SEMESTER")
    evs1 = Subject(subject_name="EVS I", code="EVS1")
    db.add_all([admin, cls_5a, sem1, evs1])
    await db.flush()

    await db.execute(insert(class_subjects).values([{"class_id": cls_5a.id, "subject_id": evs1.id}]))
    stu1 = Student(roll_no="1", name="Student 1", class_id=cls_5a.id)
    stu2 = Student(roll_no="2", name="Student 2", class_id=cls_5a.id)
    db.add_all([stu1, stu2])

    overall_pct_scale = GradingScale(name="STD_5_PCT", basis="PERCENT")
    evs_marks_scale = GradingScale(name="EVS_60_MARKS", basis="MARKS")
    db.add_all([overall_pct_scale, evs_marks_scale])
    await db.flush()

    for idx, (g, mv) in enumerate([("A1", 91), ("A2", 81), ("B1", 71), ("D", 0)], start=1):
        db.add(GradeBand(scale_id=overall_pct_scale.id, grade=g, min_value=Decimal(mv), is_fail=False, sort_order=idx))

    for idx, (g, mv) in enumerate([("A1", 56), ("A2", 49), ("B1", 43), ("D", 0)], start=1):
        db.add(GradeBand(scale_id=evs_marks_scale.id, grade=g, min_value=Decimal(mv), is_fail=False, sort_order=idx))

    scheme = ResultScheme(
        class_name="5",
        academic_year=acad_year,
        version=1,
        name="Std 5 Marks Scale Test",
        status="DRAFT",
        overall_scale_id=overall_pct_scale.id,
        pass_percent=Decimal("35"),
        percent_decimals=2,
        rounding_mode="HALF_UP",
    )
    db.add(scheme)
    await db.flush()

    se_sem1 = SchemeExam(
        scheme_id=scheme.id, exam_type_id=sem1.id, kind="DIRECT", display_order=1, is_final=True, show_pass_fail=True
    )
    db.add(se_sem1)
    await db.flush()
    db.add(SchemeSubject(scheme_id=scheme.id, subject_id=evs1.id, kind="SCORED", counts_in_total=True, counts_in_pass=True, display_order=1))
    db.add(SchemeComponent(scheme_exam_id=se_sem1.id, subject_id=evs1.id, code="TOTAL", display_label="Total", max_marks=Decimal("60"), display_order=1))
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    try:
        # Assign MARKS scale to SCORED subject via PUT /subjects
        put_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{scheme.id}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": evs1.id,
                        "kind": "SCORED",
                        "counts_in_total": True,
                        "counts_in_pass": True,
                        "grade_scale_id": evs_marks_scale.id,
                        "display_order": 1,
                    }
                ]
            },
        )
        assert put_res.status_code == 200, put_res.text
        assert put_res.json()["subjects"][0]["grade_scale_id"] == evs_marks_scale.id

        act_res = await async_client.post(f"/api/v1/admin/result-schemes/{scheme.id}/activate")
        assert act_res.status_code == 200, act_res.text

        # Student 1: 56/60 -> A1 (meets marks >= 56)
        p1 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu1.id,
                "subject_id": evs1.id,
                "exam_type_id": sem1.id,
                "component_code": "TOTAL",
                "marks_obtained": 56,
                "mark_status": "ENTERED",
            },
        )
        assert p1.status_code == 200, p1.text
        assert p1.json()["grade"] == "A1"

        # Student 2: 55/60 (91.67% on PERCENT would be A1, but on MARKS A1=56 it must be A2)
        p2 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu2.id,
                "subject_id": evs1.id,
                "exam_type_id": sem1.id,
                "component_code": "TOTAL",
                "marks_obtained": 55,
                "mark_status": "ENTERED",
            },
        )
        assert p2.status_code == 200, p2.text
        assert p2.json()["grade"] == "A2"
    finally:
        app.dependency_overrides.pop(require_admin, None)
