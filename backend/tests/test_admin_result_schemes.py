"""Tests for admin_result_schemes and admin_grading_scales APIs."""
from decimal import Decimal
import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.main import app
from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
from app.models.result_scheme import SchemeSubject
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.services.result_engine import (
    ComponentConfig,
    ExamConfig,
    ExamOverallResult,
    SchemeConfig,
    SubjectConfig,
    compute_exam_overall,
    compute_subject,
    final_result,
)


async def _seed_base(db: AsyncSession):
    admin = Teacher(
        teacher_id="ADM_SCH",
        name="Admin",
        email="admsch@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    teacher = Teacher(
        teacher_id="TCH_SCH",
        name="Teacher",
        email="tchsch@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    klass = SchoolClass(class_name="8", division="A")
    s1 = Subject(subject_name="English", code="ENG8")
    s2 = Subject(subject_name="Math", code="MAT8")
    e1 = ExamType(name="Sem I", category="SEMESTER")
    e2 = ExamType(name="Sem II", category="SEMESTER")
    e_ann = ExamType(name="Annual", category="SEMESTER")
    db.add_all([admin, teacher, klass, s1, s2, e1, e2, e_ann])
    await db.flush()

    await db.execute(
        insert(class_subjects).values([{"class_id": klass.id, "subject_id": s1.id}])
    )
    stu = Student(roll_no="1", name="Stu One", class_id=klass.id)
    db.add(stu)
    await db.commit()
    return admin, teacher, klass, s1, s2, e1, e2, e_ann, stu


@pytest.mark.asyncio
async def test_teacher_gets_403_on_scheme_and_scale_endpoints(db: AsyncSession, async_client):
    _admin, teacher, *_ = await _seed_base(db)
    app.dependency_overrides[get_current_user] = lambda: teacher
    try:
        r1 = await async_client.get("/api/v1/admin/result-schemes/")
        r2 = await async_client.get("/api/v1/admin/grading-scales/")
        assert r1.status_code == 403
        assert r2.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_scheme_lifecycle_validation_copy_and_409_on_active(db: AsyncSession, async_client):
    admin, _teacher, klass, s1, s2, e1, e2, e_ann, stu = await _seed_base(db)
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # 1. Create a grading scale with a gap (min 10 instead of 0) to test validation error
        bad_scale = await async_client.post(
            "/api/v1/admin/grading-scales/",
            json={
                "name": "Bad Scale",
                "basis": "PERCENT",
                "bands": [
                    {"grade": "A", "min_value": 75, "sort_order": 1},
                    {"grade": "B", "min_value": 10, "sort_order": 2},
                ],
            },
        )
        assert bad_scale.status_code == 201, bad_scale.text
        bad_scale_id = bad_scale.json()["id"]

        # Create a valid scale
        good_scale = await async_client.post(
            "/api/v1/admin/grading-scales/",
            json={
                "name": "Good Scale",
                "basis": "PERCENT",
                "bands": [
                    {"grade": "A", "min_value": 75, "remark": "Excellent", "sort_order": 1},
                    {"grade": "D", "min_value": 35, "remark": "Pass", "sort_order": 2},
                    {"grade": "E", "min_value": 0, "remark": "Fail", "is_fail": True, "sort_order": 3},
                ],
            },
        )
        assert good_scale.status_code == 201
        good_scale_id = good_scale.json()["id"]

        # 2. Create DRAFT scheme v1
        res_sch = await async_client.post(
            "/api/v1/admin/result-schemes/",
            json={"class_name": "8", "academic_year": "2026-27", "overall_scale_id": bad_scale_id},
        )
        assert res_sch.status_code == 201, res_sch.text
        sch_id = res_sch.json()["id"]
        assert res_sch.json()["status"] == "DRAFT"
        assert res_sch.json()["version"] == 1

        # 3. Configure subjects (s2 has max_marks=50 to trigger part-above-max error later) and exams
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/subjects",
            json={
                "subjects": [
                    {"subject_id": s1.id, "kind": "SCORED", "max_marks": 100, "display_order": 1},
                    {"subject_id": s2.id, "kind": "SCORED", "max_marks": 50, "display_order": 2},
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={
                "exams": [
                    {"exam_type_id": e1.id, "kind": "DIRECT", "display_order": 1},
                    {"exam_type_id": e2.id, "kind": "DIRECT", "display_order": 2},
                    {
                        "exam_type_id": e_ann.id,
                        "kind": "DERIVED",
                        "method": "WEIGHTED_PERCENT",
                        "display_order": 3,
                        "sources": [
                            {"source_exam_type_id": e1.id, "weight": 40},
                            {"source_exam_type_id": e2.id, "weight": 50},
                        ],
                    },
                ]
            },
        )

        # Validation should catch: scale gap, weights != 100, scored subjects without parts
        val1 = await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/validate")
        assert val1.status_code == 200
        v1_data = val1.json()
        assert v1_data["valid"] is False
        assert any("gap" in e.lower() for e in v1_data["errors"])
        assert any("100" in e for e in v1_data["errors"])
        assert any("no parts" in e.lower() for e in v1_data["errors"])

        # Activation must be blocked while errors exist
        act_fail = await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/activate")
        assert act_fail.status_code == 400

        # 4. Fix scale, weights, and add components via bulk + copy-exam
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}",
            json={"overall_scale_id": good_scale_id},
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={
                "exams": [
                    {"exam_type_id": e1.id, "kind": "DIRECT", "display_order": 1},
                    {"exam_type_id": e2.id, "kind": "DIRECT", "display_order": 2},
                    {
                        "exam_type_id": e_ann.id,
                        "kind": "DERIVED",
                        "method": "WEIGHTED_PERCENT",
                        "is_final": True,
                        "display_order": 3,
                        "sources": [
                            {"source_exam_type_id": e1.id, "weight": 50},
                            {"source_exam_type_id": e2.id, "weight": 50},
                        ],
                    },
                ]
            },
        )
        # Bulk add ORAL (20) to s1 & s2 in e1; then bulk add again to verify skip-existing
        bulk1 = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/components/bulk",
            json={
                "exam_type_ids": [e1.id],
                "subject_ids": [s1.id, s2.id],
                "code": "ORAL",
                "display_label": "Oral",
                "max_marks": 20,
            },
        )
        assert bulk1.status_code == 200
        bulk2 = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/components/bulk",
            json={
                "exam_type_ids": [e1.id],
                "subject_ids": [s1.id, s2.id],
                "code": "ORAL",
                "display_label": "Oral",
                "max_marks": 20,
            },
        )
        assert bulk2.status_code == 200
        e1_comps = next(ex for ex in bulk2.json()["exams"] if ex["exam_type_id"] == e1.id)["components"]
        assert len(e1_comps) == 2

        # Copy e1 components to e2
        cp_ex = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/components/copy-exam",
            json={"source_exam_type_id": e1.id, "target_exam_type_id": e2.id},
        )
        assert cp_ex.status_code == 200
        e2_comps = next(ex for ex in cp_ex.json()["exams"] if ex["exam_type_id"] == e2.id)["components"]
        assert len(e2_comps) == 2

        # Subject coverage: s1 in division A, s2 in no division
        cov = await async_client.get(f"/api/v1/admin/result-schemes/{sch_id}/subject-coverage")
        assert cov.status_code == 200
        assert len(cov.json()["warnings"]) == 1

        # 5. Test-calculate & preview while still DRAFT
        tc = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/test-calculate",
            json={
                "exam_type_id": e1.id,
                "marks": {
                    str(e1.id): {
                        str(s1.id): {"ORAL": {"marks_obtained": 16, "mark_status": "ENTERED"}},
                        str(s2.id): {"ORAL": {"marks_obtained": 16, "mark_status": "ENTERED"}},
                    }
                },
            },
        )
        assert tc.status_code == 200
        assert tc.json()["overall"]["grade"] == "A"

        # Seed a real Result row and preview on DRAFT
        r_row = Result(
            student_id=stu.id,
            subject_id=s1.id,
            exam_type_id=e1.id,
            class_id=klass.id,
            marks_obtained=Decimal("10"),
            total_marks=Decimal("20"),
            status="approved",
            submitted_by_id=admin.id,
        )
        db.add(r_row)
        await db.flush()
        db.add(ResultComponent(result_id=r_row.id, component_code="ORAL", marks_obtained=Decimal("10")))
        await db.commit()

        prev = await async_client.get(
            f"/api/v1/admin/result-schemes/{sch_id}/preview?class_id={klass.id}&exam_type_id={e1.id}"
        )
        assert prev.status_code == 200
        assert prev.json()["students"][0]["total_obtained"] == 10.0

        # 6. Activate v1
        act1 = await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/activate")
        assert act1.status_code == 200, act1.text
        assert act1.json()["status"] == "ACTIVE"
        assert act1.json()["activated_at"] is not None

        # 7. Editing ACTIVE scheme must return 409
        for method, url, payload in [
            ("put", f"/api/v1/admin/result-schemes/{sch_id}", {"name": "Nope"}),
            ("put", f"/api/v1/admin/result-schemes/{sch_id}/exams", {"exams": []}),
            ("put", f"/api/v1/admin/result-schemes/{sch_id}/subjects", {"subjects": []}),
            ("put", f"/api/v1/admin/result-schemes/{sch_id}/components", {"components": []}),
            ("post", f"/api/v1/admin/result-schemes/{sch_id}/components/copy-exam", {"source_exam_type_id": e1.id, "target_exam_type_id": e2.id}),
            ("post", f"/api/v1/admin/result-schemes/{sch_id}/components/bulk", {"exam_type_ids": [e1.id], "subject_ids": [s1.id], "code": "X", "display_label": "X", "max_marks": 10}),
        ]:
            resp = await getattr(async_client, method)(url, json=payload)
            assert resp.status_code == 409, f"{url} returned {resp.status_code}"

        # 8. Copy to v2 DRAFT, activate v2 -> v1 becomes ARCHIVED
        cp_v2 = await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/copy")
        assert cp_v2.status_code == 201
        v2_id = cp_v2.json()["id"]
        assert cp_v2.json()["version"] == 2
        assert cp_v2.json()["status"] == "DRAFT"

        act2 = await async_client.post(f"/api/v1/admin/result-schemes/{v2_id}/activate")
        assert act2.status_code == 200
        assert act2.json()["status"] == "ACTIVE"

        v1_after = await async_client.get(f"/api/v1/admin/result-schemes/{sch_id}")
        assert v1_after.json()["status"] == "ARCHIVED"

        # Copy to another standard
        cp_std9 = await async_client.post(
            f"/api/v1/admin/result-schemes/{v2_id}/copy",
            json={"target_class_name": "9"},
        )
        assert cp_std9.status_code == 201
        assert cp_std9.json()["class_name"] == "9"
        assert cp_std9.json()["version"] == 1
        assert cp_std9.json()["status"] == "DRAFT"
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_validate_component_subset_errors(db: AsyncSession, async_client):
    admin, _teacher, _klass, s1, s2, e1, e2, e_ann, _stu = await _seed_base(db)
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        sch = (
            await async_client.post(
                "/api/v1/admin/result-schemes/",
                json={"class_name": "2", "academic_year": "2026-27"},
            )
        ).json()
        sch_id = sch["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/subjects",
            json={"subjects": [{"subject_id": s1.id, "kind": "SCORED"}]},
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={
                "exams": [
                    {"exam_type_id": e1.id, "kind": "DIRECT", "display_order": 1},
                    {"exam_type_id": e2.id, "kind": "DIRECT", "display_order": 2},
                    {
                        "exam_type_id": e_ann.id,
                        "kind": "DERIVED",
                        "method": "COMPONENT_SUBSET",
                        "component_filter": "ORAL,BOGUS",
                        "subject_filter": str(s2.id),
                        "pass_marks": 0,
                        "display_order": 3,
                        "sources": [
                            {"source_exam_type_id": e1.id},
                            {"source_exam_type_id": e2.id},
                        ],
                    },
                ]
            },
        )
        val = (await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/validate")).json()
        assert val["valid"] is False
        errs = " | ".join(val["errors"])
        assert "exactly one source" in errs
        assert "not in the rulebook" in errs
        assert "greater than 0" in errs
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


async def _create_std1_4_scale(async_client):
    res = await async_client.post(
        "/api/v1/admin/grading-scales/",
        json={
            "name": "STD_1_8_TEST",
            "basis": "PERCENT",
            "bands": [
                {"grade": "A1", "min_value": 91, "is_fail": False, "sort_order": 1},
                {"grade": "A2", "min_value": 81, "is_fail": False, "sort_order": 2},
                {"grade": "B1", "min_value": 71, "is_fail": False, "sort_order": 3},
                {"grade": "B2", "min_value": 61, "is_fail": False, "sort_order": 4},
                {"grade": "C1", "min_value": 51, "is_fail": False, "sort_order": 5},
                {"grade": "C2", "min_value": 41, "is_fail": False, "sort_order": 6},
                {"grade": "D", "min_value": 0, "is_fail": False, "sort_order": 7},
            ],
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.mark.asyncio
async def test_standard_subjects_dedup_and_sync_only_draft(db: AsyncSession, async_client):
    admin = Teacher(
        teacher_id="ADM_STD1",
        name="Admin",
        email="admstd1@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c1a = SchoolClass(class_name="1", division="A")
    c1b = SchoolClass(class_name="1", division="B")
    c1c = SchoolClass(class_name="1", division="C")
    c2a = SchoolClass(class_name="2", division="A")

    mar = Subject(subject_name="Marathi", code="MAR")
    eng = Subject(subject_name="English", code="ENG")
    math = Subject(subject_name="Mathematics", code="MATH")
    kala = Subject(subject_name="Kalaa", code="KALAA")
    std2_only = Subject(subject_name="Std2 Only", code="STD2X")
    db.add_all([admin, c1a, c1b, c1c, c2a, mar, eng, math, kala, std2_only])
    await db.flush()

    await db.execute(
        insert(class_subjects).values(
            [
                {"class_id": c1a.id, "subject_id": kala.id},
                {"class_id": c1a.id, "subject_id": mar.id},
                {"class_id": c1b.id, "subject_id": mar.id},
                {"class_id": c1c.id, "subject_id": mar.id},
                {"class_id": c1b.id, "subject_id": eng.id},
                {"class_id": c1c.id, "subject_id": math.id},
                {"class_id": c2a.id, "subject_id": std2_only.id},
            ]
        )
    )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        res = await async_client.get("/api/v1/admin/result-schemes/standard-subjects?class_name=1")
        assert res.status_code == 200, res.text
        items = res.json()
        assert [i["code"] for i in items] == ["MAR", "ENG", "MATH", "KALAA"]
        assert items[0]["divisions"] == ["A", "B", "C"]
        assert all(i["code"] != "STD2X" for i in items)

        # Create scheme auto-syncs subjects with pass_marks=None
        sch_res = await async_client.post(
            "/api/v1/admin/result-schemes/",
            json={"class_name": "1", "academic_year": "2026-27"},
        )
        assert sch_res.status_code == 201
        sch = sch_res.json()
        assert len(sch["subjects"]) == 4
        assert all(s["pass_marks"] is None for s in sch["subjects"])
        assert all(s["counts_in_total"] is True for s in sch["subjects"])

        # Add a new subject to 1-A after creation; GET does not mutate, POST sync-subjects adds it
        kary = Subject(subject_name="Karyanubhav", code="KARY")
        db.add(kary)
        await db.flush()
        await db.execute(insert(class_subjects).values([{"class_id": c1a.id, "subject_id": kary.id}]))
        await db.commit()

        get_res = await async_client.get(f"/api/v1/admin/result-schemes/{sch['id']}")
        assert len(get_res.json()["subjects"]) == 4

        sync_res = await async_client.post(f"/api/v1/admin/result-schemes/{sch['id']}/sync-subjects")
        assert sync_res.status_code == 200
        assert len(sync_res.json()["subjects"]) == 5
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_std1_calculation_and_pass_marks(db: AsyncSession, async_client):
    admin = Teacher(
        teacher_id="ADM_S1C",
        name="Admin",
        email="adms1c@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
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
    db.add_all([admin, c1, mar, eng, math, art, ws, pe, sem2])
    await db.flush()
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c1.id, "subject_id": s.id} for s in (mar, eng, math, art, ws, pe)]
        )
    )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        scale_id = await _create_std1_4_scale(async_client)
        sch_id = (
            await async_client.post(
                "/api/v1/admin/result-schemes/",
                json={"class_name": "1", "academic_year": "2026-27", "overall_scale_id": scale_id},
            )
        ).json()["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={"exams": [{"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 1, "is_final": True}]},
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/subjects",
            json={
                "subjects": [
                    {"subject_id": mar.id, "kind": "SCORED", "counts_in_total": True, "display_order": 1},
                    {"subject_id": eng.id, "kind": "SCORED", "counts_in_total": True, "display_order": 2},
                    {"subject_id": math.id, "kind": "SCORED", "counts_in_total": True, "display_order": 3},
                    {"subject_id": art.id, "kind": "SCORED", "counts_in_total": True, "display_order": 4},
                    {"subject_id": ws.id, "kind": "SCORED", "counts_in_total": True, "pass_marks": 14, "display_order": 5},
                    {"subject_id": pe.id, "kind": "SCORED", "counts_in_total": True, "pass_marks": 22, "display_order": 6},
                ]
            },
        )
        comps = []
        for s in (mar, eng, math):
            comps.extend(
                [
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "AKARIKH", "display_label": "Akarik", "max_marks": 70, "display_order": 1},
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "ORAL", "display_label": "Oral", "max_marks": 10, "display_order": 2},
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "WRITTEN", "display_label": "Written", "max_marks": 20, "display_order": 3},
                ]
            )
        for s in (art, ws, pe):
            comps.extend(
                [
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "PRACTICAL", "display_label": "Practical", "max_marks": 50, "display_order": 1},
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "ACTIVITY", "display_label": "Activity", "max_marks": 50, "display_order": 2},
                ]
            )
        await async_client.put(f"/api/v1/admin/result-schemes/{sch_id}/components", json={"components": comps})

        # Std 1 example: 99 + 95 + 97 + 93 + 98 + 91 = 573 / 600, 95.5%, A1, PASS
        tc = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/test-calculate",
            json={
                "exam_type_id": sem2.id,
                "marks": {
                    str(sem2.id): {
                        str(mar.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 9}, "WRITTEN": {"marks_obtained": 20}},
                        str(eng.id): {"AKARIKH": {"marks_obtained": 67}, "ORAL": {"marks_obtained": 9}, "WRITTEN": {"marks_obtained": 19}},
                        str(math.id): {"AKARIKH": {"marks_obtained": 69}, "ORAL": {"marks_obtained": 9}, "WRITTEN": {"marks_obtained": 19}},
                        str(art.id): {"PRACTICAL": {"marks_obtained": 47}, "ACTIVITY": {"marks_obtained": 46}},
                        str(ws.id): {"PRACTICAL": {"marks_obtained": 48}, "ACTIVITY": {"marks_obtained": 50}},
                        str(pe.id): {"PRACTICAL": {"marks_obtained": 45}, "ACTIVITY": {"marks_obtained": 46}},
                    }
                },
            },
        )
        assert tc.status_code == 200, tc.text
        ov = tc.json()["overall"]
        assert ov["total_obtained"] == 573.0
        assert ov["total_max"] == 600.0
        assert ov["percentage"] == 95.5
        assert ov["grade"] == "A1"
        assert ov["result_status"] == "PASS"

        # Std 1 pass marks boundary: Work experience 13 fails, 14 passes; PE 21 fails, 22 passes
        tc_fail = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/test-calculate",
            json={
                "exam_type_id": sem2.id,
                "marks": {
                    str(sem2.id): {
                        str(mar.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 10}, "WRITTEN": {"marks_obtained": 20}},
                        str(eng.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 10}, "WRITTEN": {"marks_obtained": 20}},
                        str(math.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 10}, "WRITTEN": {"marks_obtained": 20}},
                        str(art.id): {"PRACTICAL": {"marks_obtained": 50}, "ACTIVITY": {"marks_obtained": 50}},
                        str(ws.id): {"PRACTICAL": {"marks_obtained": 7}, "ACTIVITY": {"marks_obtained": 6}},
                        str(pe.id): {"PRACTICAL": {"marks_obtained": 11}, "ACTIVITY": {"marks_obtained": 10}},
                    }
                },
            },
        )
        by_sid_fail = {s["subject_id"]: s for s in tc_fail.json()["subjects"]}
        assert by_sid_fail[ws.id]["status"] == "FAIL"
        assert by_sid_fail[pe.id]["status"] == "FAIL"
        assert tc_fail.json()["overall"]["result_status"] == "FAIL"

        tc_pass = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/test-calculate",
            json={
                "exam_type_id": sem2.id,
                "marks": {
                    str(sem2.id): {
                        str(mar.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 10}, "WRITTEN": {"marks_obtained": 20}},
                        str(eng.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 10}, "WRITTEN": {"marks_obtained": 20}},
                        str(math.id): {"AKARIKH": {"marks_obtained": 70}, "ORAL": {"marks_obtained": 10}, "WRITTEN": {"marks_obtained": 20}},
                        str(art.id): {"PRACTICAL": {"marks_obtained": 50}, "ACTIVITY": {"marks_obtained": 50}},
                        str(ws.id): {"PRACTICAL": {"marks_obtained": 7}, "ACTIVITY": {"marks_obtained": 7}},
                        str(pe.id): {"PRACTICAL": {"marks_obtained": 11}, "ACTIVITY": {"marks_obtained": 11}},
                    }
                },
            },
        )
        by_sid_pass = {s["subject_id"]: s for s in tc_pass.json()["subjects"]}
        assert by_sid_pass[ws.id]["status"] == "PASS"
        assert by_sid_pass[pe.id]["status"] == "PASS"
        assert tc_pass.json()["overall"]["result_status"] == "PASS"

        # Verify counts_in_total=False and is_final in pure engine
        sub_count_false = compute_subject(
            {"PRACTICAL": 40, "ACTIVITY": 40},
            SubjectConfig(
                subject_id=99,
                components=(
                    ComponentConfig("PRACTICAL", Decimal("50")),
                    ComponentConfig("ACTIVITY", Decimal("50")),
                ),
                counts_in_total=False,
                pass_marks=Decimal("35"),
            ),
        )
        sub_main = compute_subject(
            {"TOTAL": 80},
            SubjectConfig(
                subject_id=1,
                components=(ComponentConfig("TOTAL", Decimal("100")),),
                counts_in_total=True,
                pass_marks=Decimal("35"),
            ),
        )
        ov_excl = compute_exam_overall([sub_main, sub_count_false])
        assert ov_excl.total_obtained == Decimal("80.00")
        assert ov_excl.total_max == Decimal("100.00")

        scheme_cfg = SchemeConfig(
            id=1,
            class_name="1",
            academic_year="2026-27",
            version=1,
            name="Test",
            status="ACTIVE",
            overall_scale=None,
            pass_percent=Decimal("35"),
            exams=(
                ExamConfig(scheme_exam_id=1, exam_type_id=1, exam_name="Sem 1", is_final=False),
                ExamConfig(scheme_exam_id=2, exam_type_id=2, exam_name="Sem 2", is_final=True),
            ),
        )
        ov_s1 = ExamOverallResult(Decimal("50"), Decimal("100"), Decimal("50"), Decimal("50"), None, "PASS")
        ov_s2 = ExamOverallResult(Decimal("90"), Decimal("100"), Decimal("90"), Decimal("90"), None, "PASS")
        assert final_result(scheme_cfg, {1: ov_s1, 2: ov_s2}).total_obtained == Decimal("90")
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_std3_calculation_and_grades(db: AsyncSession, async_client):
    admin = Teacher(
        teacher_id="ADM_S3C",
        name="Admin",
        email="adms3c@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c3 = SchoolClass(class_name="3", division="A")
    mar = Subject(subject_name="Marathi", code="MAR")
    eng = Subject(subject_name="English", code="ENG")
    math = Subject(subject_name="Mathematics", code="MATH")
    evs = Subject(subject_name="Parisar Abhayaas", code="PRAB")
    art = Subject(subject_name="Kalaa", code="KALAA")
    ws = Subject(subject_name="Karyanubhav", code="KARY")
    pe = Subject(subject_name="Sharirik Shikshan", code="SHAR")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, c3, mar, eng, math, evs, art, ws, pe, sem2])
    await db.flush()
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c3.id, "subject_id": s.id} for s in (mar, eng, math, evs, art, ws, pe)]
        )
    )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        scale_id = await _create_std1_4_scale(async_client)
        sch_id = (
            await async_client.post(
                "/api/v1/admin/result-schemes/",
                json={"class_name": "3", "academic_year": "2026-27", "overall_scale_id": scale_id},
            )
        ).json()["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={"exams": [{"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 1, "is_final": True}]},
        )
        comps = []
        for s in (mar, eng, math, evs):
            comps.extend(
                [
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "AKARIKH", "display_label": "Akarik", "max_marks": 60, "display_order": 1},
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "ORAL", "display_label": "Oral", "max_marks": 10, "display_order": 2},
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "WRITTEN", "display_label": "Written", "max_marks": 30, "display_order": 3},
                ]
            )
        for s in (art, ws, pe):
            comps.extend(
                [
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "PRACTICAL", "display_label": "Practical", "max_marks": 50, "display_order": 1},
                    {"exam_type_id": sem2.id, "subject_id": s.id, "code": "ACTIVITY", "display_label": "Activity", "max_marks": 50, "display_order": 2},
                ]
            )
        await async_client.put(f"/api/v1/admin/result-schemes/{sch_id}/components", json={"components": comps})

        tc = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/test-calculate",
            json={
                "exam_type_id": sem2.id,
                "marks": {
                    str(sem2.id): {
                        str(mar.id): {"AKARIKH": {"marks_obtained": 42}, "ORAL": {"marks_obtained": 9}, "WRITTEN": {"marks_obtained": 17}},
                        str(eng.id): {"AKARIKH": {"marks_obtained": 49}, "ORAL": {"marks_obtained": 8}, "WRITTEN": {"marks_obtained": 19}},
                        str(math.id): {"AKARIKH": {"marks_obtained": 43}, "ORAL": {"marks_obtained": 8}, "WRITTEN": {"marks_obtained": 13}},
                        str(evs.id): {"AKARIKH": {"marks_obtained": 35}, "ORAL": {"marks_obtained": 8}, "WRITTEN": {"marks_obtained": 13}},
                        str(art.id): {"PRACTICAL": {"marks_obtained": 41}, "ACTIVITY": {"marks_obtained": 47}},
                        str(ws.id): {"PRACTICAL": {"marks_obtained": 41}, "ACTIVITY": {"marks_obtained": 42}},
                        str(pe.id): {"PRACTICAL": {"marks_obtained": 44}, "ACTIVITY": {"marks_obtained": 45}},
                    }
                },
            },
        )
        assert tc.status_code == 200, tc.text
        data = tc.json()
        ov = data["overall"]
        assert ov["total_obtained"] == 524.0
        assert ov["total_max"] == 700.0
        assert ov["percentage"] == 74.86
        assert ov["grade"] == "B1"
        assert ov["result_status"] == "PASS"

        grades_by_sid = {s["subject_id"]: s["grade"] for s in data["subjects"]}
        assert [
            grades_by_sid[mar.id],
            grades_by_sid[eng.id],
            grades_by_sid[math.id],
            grades_by_sid[evs.id],
            grades_by_sid[art.id],
            grades_by_sid[ws.id],
            grades_by_sid[pe.id],
        ] == ["B2", "B1", "B2", "C1", "A2", "A2", "A2"]
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_final_result_modes_and_activation_requires_final(db: AsyncSession, async_client):
    admin = Teacher(
        teacher_id="ADM_FR",
        name="Admin",
        email="admfr@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c9 = SchoolClass(class_name="9", division="A")
    mar = Subject(subject_name="Marathi", code="MAR")
    sem1 = ExamType(name="Semester 1", category="SEMESTER")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    ann = ExamType(name="Annual", category="SEMESTER")
    db.add_all([admin, c9, mar, sem1, sem2, ann])
    await db.flush()
    await db.execute(insert(class_subjects).values([{"class_id": c9.id, "subject_id": mar.id}]))
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        scale_id = await _create_std1_4_scale(async_client)
        sch_id = (
            await async_client.post(
                "/api/v1/admin/result-schemes/",
                json={"class_name": "9", "academic_year": "2026-27", "overall_scale_id": scale_id},
            )
        ).json()["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={
                "exams": [
                    {"exam_type_id": sem1.id, "kind": "DIRECT", "display_order": 1, "is_final": False},
                    {"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 2, "is_final": False},
                ]
            },
        )
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/components",
            json={
                "components": [
                    {"exam_type_id": sem1.id, "subject_id": mar.id, "code": "TOTAL", "display_label": "Total", "max_marks": 100},
                    {"exam_type_id": sem2.id, "subject_id": mar.id, "code": "TOTAL", "display_label": "Total", "max_marks": 100},
                ]
            },
        )

        # Activation must be blocked when no exam has is_final=True
        val_no_final = (await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/validate")).json()
        assert val_no_final["valid"] is False
        assert any("final" in e.lower() for e in val_no_final["errors"])
        act_blocked = await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/activate")
        assert act_blocked.status_code == 400

        # AVERAGE_SEM_1_2 creates derived Annual with AVERAGE_MARKS and marks it is_final
        avg_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/final-result",
            json={"mode": "AVERAGE_SEM_1_2", "missing_source_policy": "USE_AVAILABLE"},
        )
        assert avg_res.status_code == 200, avg_res.text
        avg_data = avg_res.json()
        assert avg_data["missing_source_policy"] == "USE_AVAILABLE"
        finals = [e for e in avg_data["exams"] if e["is_final"]]
        assert len(finals) == 1
        assert finals[0]["exam_type_id"] == ann.id
        assert finals[0]["kind"] == "DERIVED"
        assert finals[0]["method"] == "AVERAGE_MARKS"
        assert finals[0]["subject_round_decimals"] == 0
        assert finals[0]["subject_round_mode"] == "HALF_UP"
        assert {s["source_exam_type_id"] for s in finals[0]["sources"]} == {sem1.id, sem2.id}

        # SEMESTER_2_ONLY sets Semester 2 as the single is_final and removes derived Annual config
        s2_res = await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/final-result",
            json={"mode": "SEMESTER_2_ONLY"},
        )
        assert s2_res.status_code == 200, s2_res.text
        s2_data = s2_res.json()
        finals_after = [e for e in s2_data["exams"] if e["is_final"]]
        assert len(finals_after) == 1
        assert finals_after[0]["exam_type_id"] == sem2.id
        assert all(e["exam_type_id"] != ann.id for e in s2_data["exams"])

        # Activation succeeds once exactly one is_final exists
        act_ok = await async_client.post(f"/api/v1/admin/result-schemes/{sch_id}/activate")
        assert act_ok.status_code == 200, act_ok.text
        assert act_ok.json()["status"] == "ACTIVE"
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_save_components_round_trip_and_copy_exam(db: AsyncSession, async_client):
    admin = Teacher(
        teacher_id="ADM_RT",
        name="Admin",
        email="admrt@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    c1 = SchoolClass(class_name="1", division="A")
    mar = Subject(subject_name="Marathi", code="MAR")
    art = Subject(subject_name="Kalaa", code="KALAA")
    ut1 = ExamType(name="Unit Test 1", category="UNIT")
    sem1 = ExamType(name="Semester 1", category="SEMESTER")
    sem2 = ExamType(name="Semester 2", category="SEMESTER")
    db.add_all([admin, c1, mar, art, ut1, sem1, sem2])
    await db.flush()
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c1.id, "subject_id": mar.id}, {"class_id": c1.id, "subject_id": art.id}]
        )
    )
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        sch = (
            await async_client.post(
                "/api/v1/admin/result-schemes/",
                json={"class_name": "1", "academic_year": "2026-27"},
            )
        ).json()
        sch_id = sch["id"]

        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/exams",
            json={
                "exams": [
                    {"exam_type_id": ut1.id, "kind": "DIRECT", "display_order": 1},
                    {"exam_type_id": sem1.id, "kind": "DIRECT", "display_order": 2},
                    {"exam_type_id": sem2.id, "kind": "DIRECT", "display_order": 3, "is_final": True},
                ]
            },
        )

        # Save UT1 first (should remain untouched when saving Sem 1 or copying Sem 1 -> Sem 2)
        r_ut1 = await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/components",
            params={"exam_type_id": ut1.id},
            json={
                "components": [
                    {
                        "exam_type_id": ut1.id,
                        "subject_id": mar.id,
                        "code": "TOTAL",
                        "display_label": "एकूण / Total",
                        "max_marks": 20,
                        "display_order": 1,
                    }
                ]
            },
        )
        assert r_ut1.status_code == 200, r_ut1.text

        # Save subjects (pass_marks, counts_in_total) + Sem 1 components
        r_subj = await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/subjects",
            json={
                "subjects": [
                    {"subject_id": mar.id, "kind": "SCORED", "counts_in_total": True, "pass_marks": 35, "display_order": 1},
                    {"subject_id": art.id, "kind": "SCORED", "counts_in_total": False, "pass_marks": 14, "display_order": 2},
                ]
            },
        )
        assert r_subj.status_code == 200, r_subj.text

        sem1_payload = [
            {"exam_type_id": sem1.id, "subject_id": mar.id, "code": "AKARIKH", "display_label": "आकारिक / Akarik", "max_marks": 70, "display_order": 1},
            {"exam_type_id": sem1.id, "subject_id": mar.id, "code": "ORAL", "display_label": "तोंडी / Oral", "max_marks": 10, "display_order": 2},
            {"exam_type_id": sem1.id, "subject_id": mar.id, "code": "WRITTEN", "display_label": "लेखी / Written", "max_marks": 20, "display_order": 3},
            {"exam_type_id": sem1.id, "subject_id": art.id, "code": "PRACTICAL", "display_label": "प्रात्यक्षिक / Practical", "max_marks": 50, "display_order": 1},
            {"exam_type_id": sem1.id, "subject_id": art.id, "code": "ACTIVITY", "display_label": "कृती/उपक्रम / Activity", "max_marks": 50, "display_order": 2},
        ]
        r_sem1 = await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/components",
            params={"exam_type_id": sem1.id},
            json={"components": sem1_payload},
        )
        assert r_sem1.status_code == 200, r_sem1.text

        # GET round trip preserves UT1, Sem 1 parts (code, label, max_marks, order), and subject rules
        fetched = (await async_client.get(f"/api/v1/admin/result-schemes/{sch_id}")).json()
        exams_by_et = {e["exam_type_id"]: e for e in fetched["exams"]}
        assert len(exams_by_et[ut1.id]["components"]) == 1
        assert float(exams_by_et[ut1.id]["components"][0]["max_marks"]) == 20.0
        sem1_comps = exams_by_et[sem1.id]["components"]
        assert len(sem1_comps) == 5
        assert [(c["subject_id"], c["code"], c["display_label"], float(c["max_marks"]), c["display_order"]) for c in sem1_comps] == [
            (mar.id, "AKARIKH", "आकारिक / Akarik", 70.0, 1),
            (art.id, "PRACTICAL", "प्रात्यक्षिक / Practical", 50.0, 1),
            (mar.id, "ORAL", "तोंडी / Oral", 10.0, 2),
            (art.id, "ACTIVITY", "कृती/उपक्रम / Activity", 50.0, 2),
            (mar.id, "WRITTEN", "लेखी / Written", 20.0, 3),
        ]
        subjs_by_id = {s["subject_id"]: s for s in fetched["subjects"]}
        assert float(subjs_by_id[mar.id]["pass_marks"]) == 35.0
        assert subjs_by_id[mar.id]["counts_in_total"] is True
        assert float(subjs_by_id[art.id]["pass_marks"]) == 14.0
        assert subjs_by_id[art.id]["counts_in_total"] is False

        # Pre-populate Sem 2 with an old part to verify overwrite=True replaces target exam only
        await async_client.put(
            f"/api/v1/admin/result-schemes/{sch_id}/components",
            params={"exam_type_id": sem2.id},
            json={
                "components": [
                    {"exam_type_id": sem2.id, "subject_id": mar.id, "code": "OLD", "display_label": "Old", "max_marks": 10, "display_order": 1}
                ]
            },
        )
        cp = await async_client.post(
            f"/api/v1/admin/result-schemes/{sch_id}/components/copy-exam",
            json={"source_exam_type_id": sem1.id, "target_exam_type_id": sem2.id, "overwrite": True},
        )
        assert cp.status_code == 200, cp.text

        fetched2 = (await async_client.get(f"/api/v1/admin/result-schemes/{sch_id}")).json()
        exams_by_et2 = {e["exam_type_id"]: e for e in fetched2["exams"]}
        # Target exam has exact copied parts
        sem2_comps = exams_by_et2[sem2.id]["components"]
        assert [(c["subject_id"], c["code"], c["display_label"], float(c["max_marks"]), c["display_order"]) for c in sem2_comps] == [
            (c["subject_id"], c["code"], c["display_label"], float(c["max_marks"]), c["display_order"])
            for c in exams_by_et2[sem1.id]["components"]
        ]
        # UT1 remains completely untouched
        assert len(exams_by_et2[ut1.id]["components"]) == 1
        assert exams_by_et2[ut1.id]["components"][0]["code"] == "TOTAL"
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)
