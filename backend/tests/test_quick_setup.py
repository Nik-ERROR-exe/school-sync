"""Tests for Quick setup preset creation, rollback on missing subjects, and Std 9 unit scale."""
from decimal import Decimal
import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.date_utils import get_current_academic_year
from app.main import app
from app.models.exam_type import ExamType
from app.models.result_scheme import GradingScale, ResultScheme
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache


async def _seed_admin(db: AsyncSession, tag: str) -> Teacher:
    admin = Teacher(
        teacher_id=f"ADM_QS_{tag}",
        name=f"Admin QS {tag}",
        email=f"admqs_{tag.lower()}@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    db.add(admin)
    await db.flush()
    return admin


async def _assign_std_subjects(
    db: AsyncSession, class_name: str, subj_defs: list[tuple[str, str]]
) -> tuple[SchoolClass, dict[str, Subject]]:
    cls = SchoolClass(class_name=class_name, division="A")
    db.add(cls)
    await db.flush()
    subjs: dict[str, Subject] = {}
    for code, name in subj_defs:
        s = (await db.scalars(select(Subject).where(Subject.code == code))).first()
        if s is None:
            s = Subject(subject_name=name, code=code)
            db.add(s)
            await db.flush()
        subjs[code] = s
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": cls.id, "subject_id": s.id} for s in subjs.values()]
        )
    )
    await db.flush()
    return cls, subjs


@pytest.mark.asyncio
async def test_quick_setup_std1_creates_exams_pass_marks_and_no_overwrite(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "STD1")
    await _assign_std_subjects(
        db,
        "1",
        [
            ("MAR", "Marathi"),
            ("ENG", "English"),
            ("MATH", "Mathematics"),
            ("KALAA", "Kalaa"),
            ("KARY", "Karyanubhav"),
            ("SHAR", "Sharirik Shikshan"),
        ],
    )
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    try:
        res = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "1", "academic_year": acad_year},
        )
        assert res.status_code == 201, res.text
        data = res.json()
        assert data["status"] == "DRAFT"
        assert data["class_name"] == "1"
        assert data["overall_scale"]["name"] == "STD_1_8"
        assert len(data["exams"]) == 4  # UT1, UT2, Sem1, Sem2

        pass_by_subj = {s["subject_id"]: float(s["pass_marks"]) for s in data["subjects"]}
        all_subjs = {s.code: s.id for s in (await db.scalars(select(Subject))).all()}
        assert pass_by_subj[all_subjs["MAR"]] == 35.0
        assert pass_by_subj[all_subjs["ENG"]] == 35.0
        assert pass_by_subj[all_subjs["MATH"]] == 35.0
        assert pass_by_subj[all_subjs["KALAA"]] == 35.0
        assert pass_by_subj[all_subjs["KARY"]] == 14.0
        assert pass_by_subj[all_subjs["SHAR"]] == 22.0

        # Calling quick-setup again when DRAFT already exists returns 409 and does not overwrite
        dup = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "1", "academic_year": acad_year},
        )
        assert dup.status_code == 409
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_quick_setup_std5_and_std6_and_missing_subject_rollback(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "STD56")
    # Std 5 missing EVS2 -> must fail 400 and roll back completely (no scheme, no scales)
    await _assign_std_subjects(
        db,
        "5",
        [
            ("MAR", "Marathi"),
            ("HIN", "Hindi"),
            ("ENG", "English"),
            ("MATH", "Mathematics"),
            ("EVS1S", "EVS I Science"),
            ("EVS1G", "EVS I Geography"),
            ("KALAA", "Kalaa"),
            ("KARY", "Karyanubhav"),
            ("SHAR", "Sharirik Shikshan"),
        ],
    )
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    try:
        fail_res = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "5", "academic_year": acad_year},
        )
        assert fail_res.status_code == 400
        assert "Add these subjects in Class-Subject first" in fail_res.json()["detail"]
        assert "EVS2" in fail_res.json()["detail"]
        assert (await db.scalar(select(func.count(ResultScheme.id)))) == 0
        assert (await db.scalar(select(func.count(GradingScale.id)))) == 0

        # Add EVS2 and run Std 5 quick-setup
        cls5 = (await db.scalars(select(SchoolClass).where(SchoolClass.class_name == "5"))).first()
        evs2 = Subject(subject_name="EVS II", code="EVS2")
        db.add(evs2)
        await db.flush()
        await db.execute(insert(class_subjects).values([{"class_id": cls5.id, "subject_id": evs2.id}]))
        await db.commit()

        ok5 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "5", "academic_year": acad_year},
        )
        assert ok5.status_code == 201, ok5.text
        assert len(ok5.json()["subjects"]) == 10
        assert (await db.scalar(select(func.count(GradingScale.id)))) == 1

        # Std 6 quick-setup reuses existing STD_1_8 scale (count remains 1)
        await _assign_std_subjects(
            db,
            "6",
            [
                ("MAR", "Marathi"),
                ("HIN", "Hindi"),
                ("ENG", "English"),
                ("MATH", "Mathematics"),
                ("SCI", "Science"),
                ("S-SCI", "Social Science"),
                ("DRAW", "Drawing"),
                ("KARY", "Karyanubhav"),
                ("SHAR", "Sharirik Shikshan"),
            ],
        )
        await db.commit()

        ok6 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "6", "academic_year": acad_year},
        )
        assert ok6.status_code == 201, ok6.text
        assert (await db.scalar(select(func.count(GradingScale.id)))) == 1
        d6 = ok6.json()
        all_subjs = {s.code: s.id for s in (await db.scalars(select(Subject))).all()}
        cpass_by_id = {s["subject_id"]: s["counts_in_pass"] for s in d6["subjects"]}
        assert cpass_by_id[all_subjs["DRAW"]] is False
        assert cpass_by_id[all_subjs["KARY"]] is False
        assert cpass_by_id[all_subjs["SHAR"]] is False
        assert cpass_by_id[all_subjs["MAR"]] is True
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_quick_setup_std9_unit_scale_89_of_180_c_vs_sem_d(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "STD9")
    cls9, subjs = await _assign_std_subjects(
        db,
        "9",
        [
            ("MAR", "Marathi"),
            ("HIN", "Hindi"),
            ("ENG", "English"),
            ("MATH1", "Maths-1"),
            ("MATH2", "Maths-2"),
            ("SCI1", "Science-1"),
            ("SCI2", "Science-2"),
            ("HIST", "History"),
            ("GEOG", "Geography"),
            ("WS", "W.S."),
            ("RSP", "R.S.P"),
            ("PE", "P.E"),
        ],
    )
    stu = Student(roll_no="1", name="Std9 Roll 1", class_id=cls9.id)
    db.add(stu)
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    try:
        qs = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "9", "academic_year": acad_year},
        )
        assert qs.status_code == 201, qs.text
        d9 = qs.json()
        assert d9["overall_scale"]["name"] == "STD_9"
        assert len(d9["groups"]) == 3
        assert len(d9["exams"]) == 5  # UT1, UT2, Sem1, Sem2, Annual

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}
        ut1_exam = next(e for e in d9["exams"] if e["exam_type_id"] == ets["Unit Test 1"])
        assert ut1_exam["show_pass_fail"] is False
        assert ut1_exam["grade_scale_id"] is not None

        # Activate quick-setup rulebook
        act = await async_client.post(f"/api/v1/admin/result-schemes/{d9['id']}/activate")
        assert act.status_code == 200, act.text

        # Enter 89/180 in Unit Test 1 -> 49.44% -> C (STD_9_10_UNIT has C at 49)
        ut_marks = [
            ("MAR", 10), ("HIN", 10), ("ENG", 10),
            ("MATH1", 10), ("MATH2", 10),
            ("SCI1", 10), ("SCI2", 10),
            ("HIST", 10), ("GEOG", 9),
        ]
        for code, val in ut_marks:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subjs[code].id,
                    "exam_type_id": ets["Unit Test 1"],
                    "component_code": "TOTAL",
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert r.status_code == 200, r.text

        ut_grid = (
            await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Unit Test 1']}")
        ).json()
        assert ut_grid["students"][0]["total_obtained"] == 89.0
        assert ut_grid["students"][0]["total_max"] == 180.0
        assert ut_grid["students"][0]["percentage"] == 49.44
        assert ut_grid["students"][0]["grade"] == "C"
        assert ut_grid["students"][0]["result_status"] is None

        # Enter 49.44% (total 296.64 -> let's use exact 297/600 or 49.44% via 89/180 equivalent; 296/600 = 49.33%, 297/600 = 49.5%)
        # In Semester 1 (total 600, STD_9 has C at 50 and D at 35), 296/600 (49.33%) -> D
        sem_parts = [
            ("MAR", "ORAL", 10), ("MAR", "WRITTEN", 39),
            ("HIN", "ORAL", 10), ("HIN", "WRITTEN", 39),
            ("ENG", "ORAL", 10), ("ENG", "WRITTEN", 39),
            ("MATH1", "ORAL", 10), ("MATH1", "MATHS_I", 20), ("MATH2", "MATHS_II", 20),
            ("SCI1", "ORAL", 10), ("SCI1", "SCI_I", 20), ("SCI2", "SCI_II", 20),
            ("HIST", "ORAL_HIST", 5), ("HIST", "HISTORY", 20),
            ("GEOG", "ORAL_GEO", 4), ("GEOG", "GEOGRAPHY", 20),
        ]
        for code, comp_code, val in sem_parts:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subjs[code].id,
                    "exam_type_id": ets["Semester 1"],
                    "component_code": comp_code,
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert r.status_code == 200, r.text

        sem_grid = (
            await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Semester 1']}")
        ).json()
        assert sem_grid["students"][0]["total_obtained"] == 296.0
        assert sem_grid["students"][0]["total_max"] == 600.0
        assert sem_grid["students"][0]["percentage"] == 49.33
        assert sem_grid["students"][0]["grade"] == "D"
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_validation_warns_when_marks_scale_subject_differs_across_exams(async_client, db):
    admin = await _seed_admin(db, "val_warn")
    await _assign_std_subjects(
        db,
        "5",
        [
            ("MAR", "Marathi"),
            ("HIN", "Hindi"),
            ("ENG", "English"),
            ("MATH", "Mathematics"),
            ("EVS1S", "EVS I Science"),
            ("EVS1G", "EVS I Geography"),
            ("EVS2", "EVS II"),
            ("KALAA", "Kalaa"),
            ("KARY", "Karyanubhav"),
            ("SHAR", "Sharirik Shikshan"),
        ],
    )
    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    try:
        qs = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "5", "academic_year": acad_year},
        )
        assert qs.status_code == 201, qs.text
        d5 = qs.json()

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}
        sem2_id = ets["Semester 2"]

        # Create a MARKS-based grade scale and assign it to the first subject
        gs_res = await async_client.post(
            "/api/v1/admin/grading-scales/",
            json={
                "name": "EVS-II marks",
                "basis": "MARKS",
                "bands": [
                    {"min_value": 35, "grade": "A1", "remark": "Excellent", "is_fail": False},
                    {"min_value": 0, "grade": "D", "remark": "Pass", "is_fail": False},
                ],
            },
        )
        assert gs_res.status_code in (200, 201), gs_res.text
        gs_id = gs_res.json()["id"]

        target_subj = d5["subjects"][0]
        subj_put = await async_client.put(
            f"/api/v1/admin/result-schemes/{d5['id']}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": s["subject_id"],
                        "kind": s["kind"],
                        "counts_in_total": s["counts_in_total"],
                        "counts_in_pass": s["counts_in_pass"],
                        "pass_marks": s["pass_marks"],
                        "slot_code": s["slot_code"],
                        "display_order": s["display_order"],
                        "grade_scale_id": gs_id if s["subject_id"] == target_subj["subject_id"] else s["grade_scale_id"],
                    }
                    for s in d5["subjects"]
                ]
            },
        )
        assert subj_put.status_code == 200, subj_put.text

        sem2_exam = next(e for e in d5["exams"] if e["exam_type_id"] == sem2_id)
        new_comps = []
        for c in sem2_exam["components"]:
            item = {
                "exam_type_id": sem2_id,
                "subject_id": c["subject_id"],
                "code": c["code"],
                "display_label": c["display_label"],
                "max_marks": 33 if c["subject_id"] == target_subj["subject_id"] else c["max_marks"],
                "include_in_total": c["include_in_total"],
                "include_in_pass": c["include_in_pass"],
                "is_required": c["is_required"],
                "display_order": c["display_order"],
            }
            new_comps.append(item)

        put_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{d5['id']}/components?exam_type_id={sem2_id}",
            json={"components": new_comps},
        )
        assert put_res.status_code == 200, put_res.text

        val_res = await async_client.post(f"/api/v1/admin/result-schemes/{d5['id']}/validate")
        assert val_res.status_code == 200, val_res.text
        warnings = val_res.json()["warnings"]
        assert any(
            "marks-based grade table" in w and "Semester 1" in w and "Semester 2" in w and "Unit Test" not in w
            for w in warnings
        ), f"Expected marks-scale mismatch warning, got: {warnings}"
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_step4_and_exam_scale_updates_do_not_change_subject_scales(async_client, db: AsyncSession):
    admin = await _seed_admin(db, "iso")
    await _assign_std_subjects(
        db,
        "1",
        [
            ("MAR", "Marathi"),
            ("ENG", "English"),
            ("MATH", "Mathematics"),
            ("KALAA", "Kalaa"),
            ("KARY", "Karyanubhav"),
            ("SHAR", "Sharirik Shikshan"),
        ],
    )
    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    try:
        qs = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "1", "academic_year": acad_year},
        )
        assert qs.status_code == 201, qs.text
        d1 = qs.json()

        # Create two extra percent scales: one for a subject, one for Step 4 / Exam
        gs_subj = (
            await async_client.post(
                "/api/v1/admin/grading-scales/",
                json={
                    "name": "Custom Subj Percent",
                    "basis": "PERCENT",
                    "bands": [
                        {"min_value": 50, "grade": "A", "remark": "Good", "is_fail": False},
                        {"min_value": 0, "grade": "B", "remark": "Pass", "is_fail": False},
                    ],
                },
            )
        ).json()
        gs_other = (
            await async_client.post(
                "/api/v1/admin/grading-scales/",
                json={
                    "name": "Other Overall Percent",
                    "basis": "PERCENT",
                    "bands": [
                        {"min_value": 60, "grade": "A", "remark": "Good", "is_fail": False},
                        {"min_value": 0, "grade": "C", "remark": "Pass", "is_fail": False},
                    ],
                },
            )
        ).json()

        # Assign gs_subj to first subject only
        first_sid = d1["subjects"][0]["subject_id"]
        put_subj = await async_client.put(
            f"/api/v1/admin/result-schemes/{d1['id']}/subjects",
            json={
                "subjects": [
                    {
                        "subject_id": s["subject_id"],
                        "kind": s["kind"],
                        "counts_in_total": s["counts_in_total"],
                        "counts_in_pass": s["counts_in_pass"],
                        "pass_marks": s["pass_marks"],
                        "slot_code": s["slot_code"],
                        "display_order": s["display_order"],
                        "grade_scale_id": gs_subj["id"] if s["subject_id"] == first_sid else None,
                    }
                    for s in d1["subjects"]
                ]
            },
        )
        assert put_subj.status_code == 200, put_subj.text

        # Step 4: update overall_scale_id and pass_percent -> subject scales must remain untouched
        put_step4 = await async_client.put(
            f"/api/v1/admin/result-schemes/{d1['id']}",
            json={"overall_scale_id": gs_other["id"], "pass_percent": 40},
        )
        assert put_step4.status_code == 200, put_step4.text
        after_step4 = put_step4.json()
        assert after_step4["overall_scale_id"] == gs_other["id"]
        for s in after_step4["subjects"]:
            expected = gs_subj["id"] if s["subject_id"] == first_sid else None
            assert s["grade_scale_id"] == expected

        # Step 1 / Step 2 exam control: update exam grade_scale_id -> subject scales must remain untouched
        exams_payload = [
            {
                "exam_type_id": e["exam_type_id"],
                "kind": e["kind"],
                "display_order": e["display_order"],
                "method": e.get("method"),
                "normalize_to": e.get("normalize_to"),
                "best_of_n": e.get("best_of_n"),
                "subject_round_decimals": e.get("subject_round_decimals"),
                "subject_round_mode": e.get("subject_round_mode"),
                "is_final": e.get("is_final", False),
                "show_pass_fail": e.get("show_pass_fail", True),
                "grade_scale_id": gs_other["id"] if idx == 0 else e.get("grade_scale_id"),
                "sources": [
                    {
                        "source_exam_type_id": src["source_exam_type_id"],
                        "weight": src.get("weight"),
                    }
                    for src in e.get("sources", [])
                ],
            }
            for idx, e in enumerate(after_step4["exams"])
        ]
        put_exams = await async_client.put(
            f"/api/v1/admin/result-schemes/{d1['id']}/exams",
            json={"exams": exams_payload},
        )
        assert put_exams.status_code == 200, put_exams.text
        after_exams = put_exams.json()
        for s in after_exams["subjects"]:
            expected = gs_subj["id"] if s["subject_id"] == first_sid else None
            assert s["grade_scale_id"] == expected

        # Validation should warn about SCORED subject having its own PERCENT table differing from overall_scale_id
        val_res = await async_client.post(f"/api/v1/admin/result-schemes/{d1['id']}/validate")
        assert val_res.status_code == 200, val_res.text
        warnings = val_res.json()["warnings"]
        assert any(
            "own percent grade table" in w and "probably unintended" in w
            for w in warnings
        ), f"Expected scored percent-scale warning, got: {warnings}"
    finally:
        app.dependency_overrides.pop(require_admin, None)


@pytest.mark.asyncio
async def test_std9_unit_exam_scale_keeps_scored_subject_scales_null_and_sem1_unchanged(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "STD9_REG")
    cls9, subjs = await _assign_std_subjects(
        db,
        "9",
        [
            ("MAR", "Marathi"),
            ("HIN", "Hindi"),
            ("ENG", "English"),
            ("MATH1", "Maths-1"),
            ("MATH2", "Maths-2"),
            ("SCI1", "Science-1"),
            ("SCI2", "Science-2"),
            ("HIST", "History"),
            ("GEOG", "Geography"),
            ("WS", "W.S."),
            ("RSP", "R.S.P"),
            ("PE", "P.E"),
        ],
    )
    stu = Student(roll_no="1", name="Std9 Reg Roll 1", class_id=cls9.id)
    db.add(stu)
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    try:
        qs = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "9", "academic_year": acad_year},
        )
        assert qs.status_code == 201, qs.text
        d9 = qs.json()

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}
        scales = (await async_client.get("/api/v1/admin/grading-scales/")).json()
        unit_scale = next(sc for sc in scales if sc["name"] == "STD_9_10_UNIT")

        # Explicitly set STD_9_10_UNIT on Unit Test 1 and Unit Test 2 through the exams API
        ut_ids = {ets["Unit Test 1"], ets["Unit Test 2"]}
        exams_payload = [
            {
                "exam_type_id": e["exam_type_id"],
                "kind": e["kind"],
                "display_order": e["display_order"],
                "method": e.get("method"),
                "normalize_to": e.get("normalize_to"),
                "best_of_n": e.get("best_of_n"),
                "subject_round_decimals": e.get("subject_round_decimals"),
                "subject_round_mode": e.get("subject_round_mode"),
                "is_final": e.get("is_final", False),
                "show_pass_fail": e.get("show_pass_fail", True),
                "grade_scale_id": unit_scale["id"] if e["exam_type_id"] in ut_ids else e.get("grade_scale_id"),
                "sources": [
                    {
                        "source_exam_type_id": src["source_exam_type_id"],
                        "weight": src.get("weight"),
                    }
                    for src in e.get("sources", [])
                ],
            }
            for e in d9["exams"]
        ]
        put_exams = await async_client.put(
            f"/api/v1/admin/result-schemes/{d9['id']}/exams",
            json={"exams": exams_payload},
        )
        assert put_exams.status_code == 200, put_exams.text
        updated = put_exams.json()

        # Every SCORED subject must still have grade_scale_id = None; GRADE_ONLY (WS, RSP, PE) keep their own scales
        for s in updated["subjects"]:
            if s["kind"] == "SCORED":
                assert s["grade_scale_id"] is None
            else:
                assert s["grade_scale_id"] is not None

        act = await async_client.post(f"/api/v1/admin/result-schemes/{d9['id']}/activate")
        assert act.status_code == 200, act.text

        # Unit Test 1: 89 of 180 (49.44%) -> grade C (STD_9_10_UNIT has C at 49)
        for code, val in [
            ("MAR", 10), ("HIN", 10), ("ENG", 10),
            ("MATH1", 10), ("MATH2", 10),
            ("SCI1", 10), ("SCI2", 10),
            ("HIST", 10), ("GEOG", 9),
        ]:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subjs[code].id,
                    "exam_type_id": ets["Unit Test 1"],
                    "component_code": "TOTAL",
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert r.status_code == 200, r.text

        ut_grid = (
            await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Unit Test 1']}")
        ).json()
        assert ut_grid["students"][0]["total_obtained"] == 89.0
        assert ut_grid["students"][0]["total_max"] == 180.0
        assert ut_grid["students"][0]["percentage"] == 49.44
        assert ut_grid["students"][0]["grade"] == "C"

        # Semester 1: 296 of 600 (49.33%) -> overall grade D (STD_9 has C at 50), Marathi 49 -> D, Hindi 50 -> C
        sem_parts = [
            ("MAR", "ORAL", 10), ("MAR", "WRITTEN", 39),
            ("HIN", "ORAL", 10), ("HIN", "WRITTEN", 40),
            ("ENG", "ORAL", 10), ("ENG", "WRITTEN", 39),
            ("MATH1", "ORAL", 10), ("MATH1", "MATHS_I", 20), ("MATH2", "MATHS_II", 20),
            ("SCI1", "ORAL", 10), ("SCI1", "SCI_I", 20), ("SCI2", "SCI_II", 20),
            ("HIST", "ORAL_HIST", 5), ("HIST", "HISTORY", 20),
            ("GEOG", "ORAL_GEO", 4), ("GEOG", "GEOGRAPHY", 19),
        ]
        for code, comp_code, val in sem_parts:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subjs[code].id,
                    "exam_type_id": ets["Semester 1"],
                    "component_code": comp_code,
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert r.status_code == 200, r.text

        sem_grid = (
            await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Semester 1']}")
        ).json()
        stu_row = sem_grid["students"][0]
        assert stu_row["total_obtained"] == 296.0
        assert stu_row["total_max"] == 600.0
        assert stu_row["percentage"] == 49.33
        assert stu_row["grade"] == "D"
        subj_by_id = {sr["subject_id"]: sr for sr in stu_row["subjects"]}
        assert subj_by_id[subjs["MAR"].id]["grade"] == "D"
        assert subj_by_id[subjs["HIN"].id]["grade"] == "C"
    finally:
        app.dependency_overrides.pop(require_admin, None)
