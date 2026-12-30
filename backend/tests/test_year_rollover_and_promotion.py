from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.config import settings
from app.core.date_utils import get_current_academic_year
from app.main import app
from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
from app.models.result_scheme import ResultScheme, SchemeExam
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache


async def _seed_admin(db: AsyncSession, tag: str) -> Teacher:
    admin = Teacher(
        teacher_id=f"ADM_YR_{tag}",
        name=f"Admin {tag}",
        email=f"admin_yr_{tag}@school.local",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    db.add(admin)
    await db.flush()
    return admin


def test_get_current_academic_year_auto_rollover_and_override(monkeypatch):
    monkeypatch.setattr(settings, "CURRENT_ACADEMIC_YEAR", None)
    monkeypatch.setattr(settings, "ACADEMIC_TERM_START", "2026-04-01")
    assert get_current_academic_year(today=date(2027, 3, 31)) == "2026-27"
    assert get_current_academic_year(today=date(2027, 4, 1)) == "2027-28"
    assert get_current_academic_year(today=date(2028, 4, 15)) == "2028-29"

    monkeypatch.setattr(settings, "CURRENT_ACADEMIC_YEAR", "2029-30")
    assert get_current_academic_year(today=date(2027, 4, 1)) == "2029-30"


@pytest.mark.asyncio
async def test_results_isolated_by_academic_year_and_cell_patch_separate_rows(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "yr_iso")
    cls1 = SchoolClass(class_name="1", division="A")
    db.add(cls1)
    await db.flush()

    subj_specs = [
        ("MAR", "Marathi"),
        ("ENG", "English"),
        ("MATH", "Mathematics"),
        ("KALAA", "Kalaa"),
        ("KARY", "Karyanubhav"),
        ("SHAR", "Sharirik Shikshan"),
    ]
    subjs = {}
    for code, name in subj_specs:
        s = Subject(code=code, subject_name=name)
        db.add(s)
        await db.flush()
        subjs[code] = s
        await db.execute(class_subjects.insert().values(class_id=cls1.id, subject_id=s.id))

    stu = Student(roll_no="1", name="Year Isolation Student", class_id=cls1.id)
    db.add(stu)
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Setup & activate 2026-27 and 2027-28 rulebooks for Std 1
        for yr in ("2026-27", "2027-28"):
            qs = await async_client.post(
                "/api/v1/admin/result-schemes/quick-setup",
                json={"class_name": "1", "academic_year": yr},
            )
            assert qs.status_code == 201, qs.text
            act = await async_client.post(f"/api/v1/admin/result-schemes/{qs.json()['id']}/activate")
            assert act.status_code == 200, act.text

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}
        sem1_id = ets["Semester 1"]

        # Save Marathi WRITTEN=18 in 2026-27
        r1 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu.id,
                "subject_id": subjs["MAR"].id,
                "exam_type_id": sem1_id,
                "component_code": "WRITTEN",
                "marks_obtained": 18,
                "mark_status": "ENTERED",
                "academic_year": "2026-27",
            },
        )
        assert r1.status_code == 200, r1.text

        # Querying 2027-28 shows NO marks for 2026-27
        grid_2728 = (
            await async_client.get(
                f"/api/v1/admin/results/class/{cls1.id}/exam/{sem1_id}?academic_year=2027-28"
            )
        ).json()
        assert grid_2728["students"][0]["total_obtained"] is None

        # Saving Marathi WRITTEN=12 in 2027-28 does NOT touch the 2026-27 row
        r2 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": stu.id,
                "subject_id": subjs["MAR"].id,
                "exam_type_id": sem1_id,
                "component_code": "WRITTEN",
                "marks_obtained": 12,
                "mark_status": "ENTERED",
                "academic_year": "2027-28",
            },
        )
        assert r2.status_code == 200, r2.text

        grid_2627_after = (
            await async_client.get(
                f"/api/v1/admin/results/class/{cls1.id}/exam/{sem1_id}?academic_year=2026-27"
            )
        ).json()
        grid_2728_after = (
            await async_client.get(
                f"/api/v1/admin/results/class/{cls1.id}/exam/{sem1_id}?academic_year=2027-28"
            )
        ).json()
        assert grid_2627_after["students"][0]["total_obtained"] == 18.0
        assert grid_2728_after["students"][0]["total_obtained"] == 12.0

        # Both rows exist separately in DB
        all_rows = list((await db.scalars(select(Result).where(Result.student_id == stu.id))).all())
        assert {r.academic_year: float(r.marks_obtained) for r in all_rows} == {
            "2026-27": 18.0,
            "2027-28": 12.0,
        }
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_promotion_deletes_std10_results_keeps_other_and_rolls_back_on_error(async_client, db: AsyncSession, monkeypatch):
    admin = await _seed_admin(db, "promo")
    cls9 = SchoolClass(class_name="9", division="A")
    cls10 = SchoolClass(class_name="10", division="A")
    subj = Subject(code="MAR", subject_name="Marathi")
    et = ExamType(name="Semester 1", category="SEMESTER", weightage=0)
    db.add_all([cls9, cls10, subj, et])
    await db.flush()

    s9 = Student(roll_no="1", name="Std9 Student", class_id=cls9.id)
    s10 = Student(roll_no="1", name="Std10 Student", class_id=cls10.id)
    db.add_all([s9, s10])
    await db.flush()

    r9 = Result(
        student_id=s9.id,
        subject_id=subj.id,
        exam_type_id=et.id,
        marks_obtained=Decimal("75"),
        total_marks=Decimal("100"),
        academic_year="2026-27",
        submitted_by_id=admin.id,
    )
    r10 = Result(
        student_id=s10.id,
        subject_id=subj.id,
        exam_type_id=et.id,
        marks_obtained=Decimal("82"),
        total_marks=Decimal("100"),
        academic_year="2026-27",
        submitted_by_id=admin.id,
    )
    db.add_all([r9, r10])
    await db.flush()
    db.add_all([
        ResultComponent(result_id=r9.id, component_code="WRITTEN", marks_obtained=Decimal("75"), mark_status="ENTERED"),
        ResultComponent(result_id=r10.id, component_code="WRITTEN", marks_obtained=Decimal("82"), mark_status="ENTERED"),
    ])
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # 1) Dry-run returns exact counts
        dry = await async_client.get("/api/v1/admin/promotion/dry-run")
        assert dry.status_code == 200, dry.text
        assert dry.json() == {"graduating_students": 1, "graduating_results": 1}

        # 2) Simulate failure mid-transaction -> verify rollback restores Std 10 student and results
        from app.api import admin_promotion

        orig_commit = db.commit
        async def fail_once():
            raise RuntimeError("Simulated DB commit failure")

        monkeypatch.setattr(db, "commit", fail_once)
        with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
            await admin_promotion.execute_promotion(body=None, current_user=admin, db=db)
        monkeypatch.setattr(db, "commit", orig_commit)

        s9_id = (await db.scalars(select(Student.id).where(Student.name == "Std9 Student"))).first()
        s10_id = (await db.scalars(select(Student.id).where(Student.name == "Std10 Student"))).first()
        assert s9_id is not None and s10_id is not None
        r9_id = (await db.scalars(select(Result.id).where(Result.student_id == s9_id))).first()
        r10_id = (await db.scalars(select(Result.id).where(Result.student_id == s10_id))).first()
        cls10_id = (await db.scalars(select(SchoolClass.id).where(SchoolClass.class_name == "10"))).first()
        assert r9_id is not None and r10_id is not None and cls10_id is not None
        await db.refresh(admin)

        assert (await db.scalars(select(Student).where(Student.id == s10_id))).first() is not None
        assert (await db.scalars(select(Result).where(Result.id == r10_id))).first() is not None

        # 3) Normal execution succeeds: Std 10 deleted with its results; Std 9 promoted and keeps results
        exe = await async_client.post("/api/v1/admin/promotion/execute")
        assert exe.status_code == 200, exe.text
        body = exe.json()
        assert body["graduated_count"] == 1
        assert body["promoted_count"] == 1

        assert (await db.scalars(select(Student).where(Student.id == s10_id))).first() is None
        assert (await db.scalars(select(Result).where(Result.id == r10_id))).first() is None
        s9_after = (await db.scalars(select(Student).where(Student.id == s9_id))).first()
        assert s9_after is not None and s9_after.class_id == cls10_id
        assert (await db.scalars(select(Result).where(Result.id == r9_id))).first() is not None
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_rollover_creates_drafts_skips_existing_and_skips_invalid_sources(async_client, db: AsyncSession):
    admin = await _seed_admin(db, "roll")
    cls1 = SchoolClass(class_name="1", division="A")
    cls2 = SchoolClass(class_name="2", division="A")
    db.add_all([cls1, cls2])
    await db.flush()

    for code, name in [
        ("MAR", "Marathi"),
        ("ENG", "English"),
        ("MATH", "Mathematics"),
        ("KALAA", "Kalaa"),
        ("KARY", "Karyanubhav"),
        ("SHAR", "Sharirik Shikshan"),
    ]:
        s = Subject(code=code, subject_name=name)
        db.add(s)
        await db.flush()
        await db.execute(class_subjects.insert().values(class_id=cls1.id, subject_id=s.id))
        await db.execute(class_subjects.insert().values(class_id=cls2.id, subject_id=s.id))
    await db.commit()

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Std 1 valid ACTIVE in 2026-27
        qs1 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "1", "academic_year": "2026-27"},
        )
        assert qs1.status_code == 201
        assert (await async_client.post(f"/api/v1/admin/result-schemes/{qs1.json()['id']}/activate")).status_code == 200

        # Std 2 valid ACTIVE in 2026-27 AND already has a DRAFT in 2027-28 -> should be skipped
        qs2 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "2", "academic_year": "2026-27"},
        )
        assert qs2.status_code == 201
        assert (await async_client.post(f"/api/v1/admin/result-schemes/{qs2.json()['id']}/activate")).status_code == 200
        qs2_next = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "2", "academic_year": "2027-28"},
        )
        assert qs2_next.status_code == 201

        # Std 3 invalid ACTIVE in 2026-27 (no overall scale, no exams) -> skipped with validation reason
        bad_scheme = ResultScheme(
            class_name="3",
            academic_year="2026-27",
            version=1,
            name="Invalid Std 3",
            status="ACTIVE",
            overall_scale_id=None,
            pass_percent=Decimal("35"),
        )
        db.add(bad_scheme)
        await db.commit()

        roll = await async_client.post(
            "/api/v1/admin/result-schemes/rollover",
            json={"from_year": "2026-27", "to_year": "2027-28"},
        )
        assert roll.status_code == 200, roll.text
        data = roll.json()
        assert [c["class_name"] for c in data["created"]] == ["1"]
        skipped_by_cls = {s["class_name"]: s["reason"] for s in data["skipped"]}
        assert "2" in skipped_by_cls and "Already has a rulebook" in skipped_by_cls["2"]
        assert "3" in skipped_by_cls and skipped_by_cls["3"]

        # Verify created Std 1 2027-28 rulebook is DRAFT
        list_2728 = (
            await async_client.get("/api/v1/admin/result-schemes/?class_name=1&academic_year=2027-28")
        ).json()
        assert len(list_2728) == 1
        assert list_2728[0]["status"] == "DRAFT"

        # Academic years endpoint includes current_year + generated range
        ay = await async_client.get("/api/v1/admin/result-schemes/academic-years")
        assert ay.status_code == 200
        assert "2026-27" in ay.json()["years"]
        assert "2027-28" in ay.json()["years"]
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)
