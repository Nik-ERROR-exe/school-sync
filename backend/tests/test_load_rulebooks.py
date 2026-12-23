"""SQLite tests for backend/scripts/load_rulebooks.py and YAML seed files."""
from pathlib import Path

import pytest
import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.date_utils import get_current_academic_year
from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
from app.models.result_scheme import (
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeSubject,
)
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from scripts.load_rulebooks import load_rulebooks


async def _seed_subjects_and_exams(db: AsyncSession) -> dict[str, Subject]:
    """Seed DB subjects and Semester 1 / Semester 2 exam types (no PAT or Annual)."""
    subject_names = [
        ("Marathi", "MAR"),
        ("English", "ENG"),
        ("Mathematics", "MATH"),
        ("Hindi", "HIN"),
        ("Environmental Studies", "EVS"),
        ("Science", "SCI"),
        ("Social Science", "SOC"),
        ("Drawing", "ART"),
        ("Karyanubhav", "WS"),
        ("Sharirik Shikshan", "PE"),
    ]
    subjects: dict[str, Subject] = {}
    for name, code in subject_names:
        s = Subject(subject_name=name, code=code)
        db.add(s)
        subjects[name] = s

    for et_name in ("Semester 1", "Semester 2"):
        db.add(ExamType(name=et_name, category="SEMESTER"))

    await db.flush()
    return subjects


@pytest.mark.asyncio
async def test_load_rulebooks_dry_run_writes_nothing(db: AsyncSession):
    await _seed_subjects_and_exams(db)
    report = await load_rulebooks(db, dry_run=True)

    assert not report.has_missing
    assert len(report.scales_created) == 6
    assert report.schemes_created == ["1", "2", "3", "4", "6", "7", "8"]

    scale_count = (await db.execute(select(func.count(GradingScale.id)))).scalar_one()
    scheme_count = (await db.execute(select(func.count(ResultScheme.id)))).scalar_one()
    assert scale_count == 0
    assert scheme_count == 0


@pytest.mark.asyncio
async def test_load_rulebooks_creates_expected_rows_and_is_idempotent(db: AsyncSession):
    subjects = await _seed_subjects_and_exams(db)

    # First run
    report1 = await load_rulebooks(db, dry_run=False)
    assert not report1.has_missing
    assert set(report1.scales_created) == {"STD_1_8", "PAT", "STD_9", "STD_9_10_UNIT", "STD_9_WS", "STD_9_RSP_PE"}
    assert report1.schemes_created == ["1", "2", "3", "4", "6", "7", "8"]
    assert report1.schemes_skipped == []

    expected_year = get_current_academic_year()
    schemes = list((await db.execute(select(ResultScheme))).scalars().all())
    assert len(schemes) == 7
    assert all(s.status == "DRAFT" for s in schemes)
    assert all(s.academic_year == expected_year for s in schemes)

    # Std 2 skips disabled PAT exam -> only Semester 1 and Semester 2
    std2 = next(s for s in schemes if s.class_name == "2")
    std2_exams = list(
        (await db.execute(select(SchemeExam).where(SchemeExam.scheme_id == std2.id))).scalars().all()
    )
    assert len(std2_exams) == 2
    assert all(e.method != "COMPONENT_SUBSET" for e in std2_exams)

    # Part code AKARIKH is used instead of FA
    comp_codes = set(
        (await db.execute(select(SchemeComponent.code))).scalars().all()
    )
    assert "AKARIKH" in comp_codes
    assert "FA" not in comp_codes

    # Verify Std 6 counts_in_pass=False on Drawing/Karyanubhav/Sharirik Shikshan
    std6 = next(s for s in schemes if s.class_name == "6")
    std6_subjs = list(
        (await db.execute(select(SchemeSubject).where(SchemeSubject.scheme_id == std6.id))).scalars().all()
    )
    no_pass_ids = {ss.subject_id for ss in std6_subjs if not ss.counts_in_pass}
    assert no_pass_ids == {
        subjects["Drawing"].id,
        subjects["Karyanubhav"].id,
        subjects["Sharirik Shikshan"].id,
    }

    # Never inserts students, marks, or users
    assert (await db.execute(select(func.count(Student.id)))).scalar_one() == 0
    assert (await db.execute(select(func.count(Result.id)))).scalar_one() == 0
    assert (await db.execute(select(func.count(ResultComponent.id)))).scalar_one() == 0
    assert (await db.execute(select(func.count(Teacher.id)))).scalar_one() == 0

    # Second run: completely idempotent
    report2 = await load_rulebooks(db, dry_run=False)
    assert report2.scales_created == []
    assert len(report2.scales_reused) == 6
    assert report2.schemes_created == []
    assert report2.schemes_skipped == ["1", "2", "3", "4", "6", "7", "8"]
    assert (await db.execute(select(func.count(ResultScheme.id)))).scalar_one() == 7
    assert (await db.execute(select(func.count(GradingScale.id)))).scalar_one() == 6


@pytest.mark.asyncio
async def test_load_rulebooks_single_standard_missing_abort_and_std9_disabled(db: AsyncSession):
    # Empty DB -> missing subjects and exam types -> abort without writing anything
    report_missing = await load_rulebooks(db, dry_run=False, standard="1")
    assert report_missing.has_missing
    assert len(report_missing.missing_subjects) > 0
    assert len(report_missing.missing_exam_types) > 0
    assert (await db.execute(select(func.count(GradingScale.id)))).scalar_one() == 0
    assert (await db.execute(select(func.count(ResultScheme.id)))).scalar_one() == 0

    # Verify std_9.yaml is disabled and uses W.S. / groups (not Work experience)
    std9_path = Path(__file__).resolve().parent.parent / "seed" / "rulebooks" / "std_9.yaml"
    std9 = yaml.safe_load(std9_path.read_text(encoding="utf-8"))
    assert std9.get("enabled") is False
    subj_names = [s["name"] for s in std9["subjects"]]
    assert "W.S." in subj_names
    assert "Maths-1" in subj_names and "Maths-2" in subj_names
    assert "Work experience" not in subj_names
    assert len(std9.get("groups") or []) == 3

    # Seed DB and load only standard 1
    await _seed_subjects_and_exams(db)
    report_std1 = await load_rulebooks(db, dry_run=False, standard="1")
    assert not report_std1.has_missing
    assert report_std1.schemes_created == ["1"]
    assert (await db.execute(select(func.count(ResultScheme.id)))).scalar_one() == 1
