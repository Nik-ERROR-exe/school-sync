"""Tests for admin_result_schemes and admin_grading_scales APIs."""
from decimal import Decimal
import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.main import app
from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher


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


@pytest.mark.asyncio
async def test_validate_component_subset_errors(db: AsyncSession, async_client):
    admin, _teacher, _klass, s1, s2, e1, e2, e_ann, _stu = await _seed_base(db)
    app.dependency_overrides[require_admin] = lambda: admin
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
