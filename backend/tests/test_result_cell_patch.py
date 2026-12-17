"""Tests for PATCH /admin/results/cell, PATCH /teacher/results/cell, and rulebook subject order."""
import asyncio
from decimal import Decimal
import httpx
import pytest
from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_current_user, require_admin
from app.core.date_utils import get_current_academic_year
from app.database import Base, get_db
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
from app.models.teacher import Teacher
from app.models.teacher_class import TeacherClass
from app.models.teacher_class_subject import TeacherClassSubject
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache


async def _seed_std3_rulebook_env(
    db: AsyncSession,
    *,
    zero_display_order: bool = False,
):
    invalidate_active_scheme_cache(db)
    admin = Teacher(
        teacher_id="ADM_CELL",
        name="Admin Cell",
        email="admcell@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    teacher = Teacher(
        teacher_id="TCH_CELL",
        name="Teacher Cell",
        email="tchcell@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    other_teacher = Teacher(
        teacher_id="TCH_OTHER",
        name="Other Teacher",
        email="tchother@school.edu",
        password_hash="x" * 60,
        role="TEACHER",
        status="ACTIVE",
    )
    c3 = SchoolClass(class_name="3", division="A")

    # Deliberately create in alphabetical / mixed order to prove rulebook order wins
    eng = Subject(subject_name="English", code="ENG")
    art = Subject(subject_name="Kalaa", code="KALAA")
    work = Subject(subject_name="Karyanubhav", code="KARY")
    mar = Subject(subject_name="Marathi", code="MAR")
    math = Subject(subject_name="Mathematics", code="MATH")
    evs = Subject(subject_name="Parisar Abhayaas", code="PRAB")
    pe = Subject(subject_name="Sharirik Shikshan", code="SHAR")

    sem1 = ExamType(name="Semester 1", category="SEMESTER")
    db.add_all([admin, teacher, other_teacher, c3, eng, art, work, mar, math, evs, pe, sem1])
    await db.flush()

    all_subjects = [eng, art, work, mar, math, evs, pe]
    await db.execute(
        insert(class_subjects).values(
            [{"class_id": c3.id, "subject_id": s.id} for s in all_subjects]
        )
    )

    s1 = Student(roll_no="1", name="Student One", class_id=c3.id)
    s2 = Student(roll_no="2", name="Student Two", class_id=c3.id)
    db.add_all([s1, s2])
    db.add(TeacherClass(teacher_id=teacher.id, class_id=c3.id))
    db.add(TeacherClassSubject(teacher_id=teacher.id, class_id=c3.id, subject_id=mar.id))

    scale = GradingScale(name="STD3_CELL_SCALE", basis="PERCENT")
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

    scheme = ResultScheme(
        class_name="3",
        academic_year=get_current_academic_year(),
        version=1,
        name="Std 3 Active",
        status="ACTIVE",
        overall_scale_id=scale.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.flush()

    se = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=sem1.id,
        kind="DIRECT",
        display_order=1,
        is_final=True,
    )
    db.add(se)
    await db.flush()

    for idx, s in enumerate(all_subjects, start=1):
        db.add(
            SchemeSubject(
                scheme_id=scheme.id,
                subject_id=s.id,
                kind="SCORED",
                counts_in_total=True,
                counts_in_pass=True,
                display_order=0 if zero_display_order else idx,
            )
        )

    for s in (mar, eng, math, evs):
        db.add_all(
            [
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="AKARIKH",
                    display_label="Akarik",
                    max_marks=Decimal("50"),
                    include_in_total=True,
                    include_in_pass=True,
                    is_required=True,
                    display_order=1,
                ),
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="ORAL",
                    display_label="Oral",
                    max_marks=Decimal("10"),
                    include_in_total=True,
                    include_in_pass=True,
                    is_required=True,
                    display_order=2,
                ),
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="WRITTEN",
                    display_label="Written",
                    max_marks=Decimal("20"),
                    include_in_total=True,
                    include_in_pass=True,
                    is_required=True,
                    display_order=3,
                ),
            ]
        )

    for s in (art, work, pe):
        db.add_all(
            [
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="PRACTICAL",
                    display_label="Practical",
                    max_marks=Decimal("50"),
                    include_in_total=True,
                    include_in_pass=True,
                    is_required=True,
                    display_order=1,
                ),
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=s.id,
                    code="ACTIVITY",
                    display_label="Activity",
                    max_marks=Decimal("50"),
                    include_in_total=True,
                    include_in_pass=True,
                    is_required=True,
                    display_order=2,
                ),
            ]
        )

    await db.commit()
    return {
        "admin": admin,
        "teacher": teacher,
        "other_teacher": other_teacher,
        "class": c3,
        "subjects": {
            "ENG": eng,
            "KALAA": art,
            "KARY": work,
            "MAR": mar,
            "MATH": math,
            "PRAB": evs,
            "SHAR": pe,
        },
        "exam": sem1,
        "students": (s1, s2),
        "scheme": scheme,
    }


@pytest.mark.asyncio
async def test_cell_patch_any_order_creates_one_row_and_correct_total(
    db: AsyncSession, async_client
):
    env = await _seed_std3_rulebook_env(db)
    admin = env["admin"]
    mar = env["subjects"]["MAR"]
    sem1 = env["exam"]
    s1, s2 = env["students"]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Order 1: Akarik -> Oral -> Written
        r1 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "AKARIKH",
                "marks_obtained": 42,
            },
        )
        assert r1.status_code == 200, r1.text
        assert r1.json()["marks_obtained"] == 42.0

        r2 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "ORAL",
                "marks_obtained": 9,
            },
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["marks_obtained"] == 51.0

        r3 = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "WRITTEN",
                "marks_obtained": 17,
            },
        )
        assert r3.status_code == 200, r3.text
        d3 = r3.json()
        assert d3["marks_obtained"] == 68.0
        assert d3["total_marks"] == 80.0
        assert {c["component_code"]: c["marks_obtained"] for c in d3["components"]} == {
            "AKARIKH": 42.0,
            "ORAL": 9.0,
            "WRITTEN": 17.0,
        }

        # Verify exactly one Result row for s1 + mar + sem1
        cnt = (
            await db.execute(
                select(func.count(Result.id)).where(
                    Result.student_id == s1.id,
                    Result.subject_id == mar.id,
                    Result.exam_type_id == sem1.id,
                )
            )
        ).scalar_one()
        assert cnt == 1

        # Order 2 (reverse): Written -> Akarik -> Oral on student 2
        for code, val in [("WRITTEN", 17), ("AKARIKH", 42), ("ORAL", 9)]:
            resp = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": s2.id,
                    "subject_id": mar.id,
                    "exam_type_id": sem1.id,
                    "component_code": code,
                    "marks_obtained": val,
                },
            )
            assert resp.status_code == 200

        s2_cnt = (
            await db.execute(
                select(func.count(Result.id)).where(
                    Result.student_id == s2.id,
                    Result.subject_id == mar.id,
                    Result.exam_type_id == sem1.id,
                )
            )
        ).scalar_one()
        assert s2_cnt == 1
        final_s2_row = (
            await db.scalars(
                select(Result).where(
                    Result.student_id == s2.id,
                    Result.subject_id == mar.id,
                    Result.exam_type_id == sem1.id,
                )
            )
        ).one()
        assert float(final_s2_row.marks_obtained) == 68.0
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_concurrent_patch_different_parts_keeps_all(tmp_path):
    """Concurrent PATCH calls for different parts of the same subject preserve all parts."""
    db_file = tmp_path / "concurrent_patch.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 10},
        poolclass=NullPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("PRAGMA journal_mode=WAL"))

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False
    )

    async with session_factory() as seed_db:
        env = await _seed_std3_rulebook_env(seed_db)

    admin = env["admin"]
    mar = env["subjects"]["MAR"]
    sem1 = env["exam"]
    s1 = env["students"][0]

    # Pre-create the Result row so SQLite concurrent sessions exercise row lock +
    # component upsert (SQLite lacks pg_advisory_xact_lock for concurrent INSERTs).
    async with session_factory() as pre_db:
        res_row = Result(
            student_id=s1.id,
            subject_id=mar.id,
            exam_type_id=sem1.id,
            marks_obtained=Decimal("0"),
            total_marks=Decimal("80"),
            percentage=Decimal("0"),
            grade="D",
            status="draft",
            academic_year=get_current_academic_year(),
            scheme_id=env["scheme"].id,
            submitted_by_id=admin.id,
        )
        pre_db.add(res_row)
        await pre_db.commit()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            responses = await asyncio.gather(
                ac.patch(
                    "/api/v1/admin/results/cell",
                    json={
                        "student_id": s1.id,
                        "subject_id": mar.id,
                        "exam_type_id": sem1.id,
                        "component_code": "AKARIKH",
                        "marks_obtained": 42,
                    },
                ),
                ac.patch(
                    "/api/v1/admin/results/cell",
                    json={
                        "student_id": s1.id,
                        "subject_id": mar.id,
                        "exam_type_id": sem1.id,
                        "component_code": "ORAL",
                        "marks_obtained": 9,
                    },
                ),
                ac.patch(
                    "/api/v1/admin/results/cell",
                    json={
                        "student_id": s1.id,
                        "subject_id": mar.id,
                        "exam_type_id": sem1.id,
                        "component_code": "WRITTEN",
                        "marks_obtained": 17,
                    },
                ),
            )
        for resp in responses:
            assert resp.status_code == 200, resp.text

        async with session_factory() as check_db:
            rows = list(
                (
                    await check_db.scalars(
                        select(Result).where(
                            Result.student_id == s1.id,
                            Result.subject_id == mar.id,
                            Result.exam_type_id == sem1.id,
                        )
                    )
                ).all()
            )
            assert len(rows) == 1
            comps = list(
                (
                    await check_db.scalars(
                        select(ResultComponent).where(ResultComponent.result_id == rows[0].id)
                    )
                ).all()
            )
            by_code = {c.component_code: float(c.marks_obtained) for c in comps}
            assert by_code == {"AKARIKH": 42.0, "ORAL": 9.0, "WRITTEN": 17.0}
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_clear_cell_removes_only_that_part(db: AsyncSession, async_client):
    env = await _seed_std3_rulebook_env(db)
    admin = env["admin"]
    mar = env["subjects"]["MAR"]
    sem1 = env["exam"]
    s1 = env["students"][0]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        for code, val in [("AKARIKH", 42), ("ORAL", 9), ("WRITTEN", 17)]:
            resp = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": s1.id,
                    "subject_id": mar.id,
                    "exam_type_id": sem1.id,
                    "component_code": code,
                    "marks_obtained": val,
                },
            )
            assert resp.status_code == 200

        cleared = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "ORAL",
                "marks_obtained": None,
            },
        )
        assert cleared.status_code == 200, cleared.text
        data = cleared.json()
        assert data["marks_obtained"] == 59.0
        assert {c["component_code"]: c["marks_obtained"] for c in data["components"]} == {
            "AKARIKH": 42.0,
            "WRITTEN": 17.0,
        }
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_patch_above_max_rejected_with_readable_message(
    db: AsyncSession, async_client
):
    env = await _seed_std3_rulebook_env(db)
    admin = env["admin"]
    mar = env["subjects"]["MAR"]
    sem1 = env["exam"]
    s1 = env["students"][0]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        ok = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "ORAL",
                "marks_obtained": 9,
            },
        )
        assert ok.status_code == 200

        bad = await async_client.patch(
            "/api/v1/admin/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "ORAL",
                "marks_obtained": 15,
            },
        )
        assert bad.status_code == 400
        assert "exceeds configured max_marks" in bad.json()["detail"]["message"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_teacher_cell_patch_authorization(db: AsyncSession, async_client):
    env = await _seed_std3_rulebook_env(db)
    teacher = env["teacher"]
    other_teacher = env["other_teacher"]
    mar = env["subjects"]["MAR"]
    eng = env["subjects"]["ENG"]
    sem1 = env["exam"]
    s1 = env["students"][0]

    # Assigned teacher can patch Marathi
    app.dependency_overrides[get_current_user] = lambda: teacher
    try:
        ok = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "AKARIKH",
                "marks_obtained": 42,
            },
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["marks_obtained"] == 42.0

        # Same class, unassigned subject -> 403
        unassigned_subj = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": eng.id,
                "exam_type_id": sem1.id,
                "component_code": "AKARIKH",
                "marks_obtained": 40,
            },
        )
        assert unassigned_subj.status_code == 403

        # Unassigned teacher -> 403
        app.dependency_overrides[get_current_user] = lambda: other_teacher
        unassigned_teacher = await async_client.patch(
            "/api/v1/teacher/results/cell",
            json={
                "student_id": s1.id,
                "subject_id": mar.id,
                "exam_type_id": sem1.id,
                "component_code": "AKARIKH",
                "marks_obtained": 40,
            },
        )
        assert unassigned_teacher.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_class_endpoint_returns_subjects_in_main_first_order(
    db: AsyncSession, async_client
):
    """Even when an ACTIVE rulebook has display_order=0, read-time ordering puts main subjects first."""
    env = await _seed_std3_rulebook_env(db, zero_display_order=True)
    admin = env["admin"]
    c3 = env["class"]
    sem1 = env["exam"]
    subjs = env["subjects"]

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        grid = await async_client.get(
            f"/api/v1/admin/results/class/{c3.id}/exam/{sem1.id}"
        )
        assert grid.status_code == 200, grid.text
        names = [s["name"] for s in grid.json()["subjects"]]
        assert names == [
            "Marathi",
            "English",
            "Mathematics",
            "Parisar Abhayaas",
            "Kalaa",
            "Karyanubhav",
            "Sharirik Shikshan",
        ]

        # Test explicit custom display_order also takes effect when non-zero & distinct
        ordered = [
            subjs["MATH"],
            subjs["ENG"],
            subjs["MAR"],
            subjs["PRAB"],
            subjs["SHAR"],
            subjs["KARY"],
            subjs["KALAA"],
        ]
        for idx, s in enumerate(ordered, start=1):
            ss = (
                await db.scalars(
                    select(SchemeSubject).where(
                        SchemeSubject.scheme_id == env["scheme"].id,
                        SchemeSubject.subject_id == s.id,
                    )
                )
            ).one()
            ss.display_order = idx
        await db.commit()
        invalidate_active_scheme_cache(db)

        custom_grid = await async_client.get(
            f"/api/v1/admin/results/class/{c3.id}/exam/{sem1.id}"
        )
        assert custom_grid.status_code == 200
        assert [s["name"] for s in custom_grid.json()["subjects"]] == [
            s.subject_name for s in ordered
        ]
    finally:
        app.dependency_overrides.clear()
