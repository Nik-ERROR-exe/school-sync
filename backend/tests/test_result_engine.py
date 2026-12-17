"""Unit and integration tests for the pure result_engine, scheme_loader, and unified consumers."""
from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.core.date_utils import get_current_academic_year
from app.main import app
from app.models.exam_type import ExamType
from app.models.result_scheme import (
    GradeBand as OrmGradeBand,
    GradingScale,
    ResultScheme,
    SchemeComponent,
    SchemeExam,
    SchemeExamSource,
    SchemeSubject,
)
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.subject_exam_component import SubjectExamComponent
from app.models.teacher import Teacher
from app.schemas.result import ResultCreateWithComponents
from app.schemas.result_component import ResultComponentEntry
from app.services.result_engine import (
    MARK_STATUS_ABSENT,
    MARK_STATUS_ENTERED,
    MARK_STATUS_EXEMPT,
    MARK_STATUS_NOT_ENTERED,
    ComponentConfig,
    ComponentMarkInput,
    ExamConfig,
    ExamOverallConfig,
    ExamSourceConfig,
    GradeBand,
    GradingScaleConfig,
    RankConfig,
    RoundingMode,
    StudentOverallEntry,
    SubjectConfig,
    compute_derived_subject,
    compute_exam_overall,
    compute_rank,
    compute_subject,
    lookup_grade,
    lookup_grade_band,
    round_decimal,
)
from app.services.result_engine.scheme_loader import load_active_scheme
from app.services.result_service import create_result_batch_with_components

TEST_7_TIER_BANDS = (
    GradeBand("A1", Decimal("91")),
    GradeBand("A2", Decimal("81")),
    GradeBand("B1", Decimal("71")),
    GradeBand("B2", Decimal("61")),
    GradeBand("C1", Decimal("51")),
    GradeBand("C2", Decimal("41")),
    GradeBand("D", Decimal("0")),
)

TEST_7_TIER_SCALE = GradingScaleConfig(
    id=1, name="7-Tier", basis="PERCENT", bands=TEST_7_TIER_BANDS
)


def test_rounding_half_up_and_modes():
    assert round_decimal("42.5", 0, RoundingMode.HALF_UP) == Decimal("43")
    assert round_decimal("41.5", 0, RoundingMode.HALF_UP) == Decimal("42")
    assert round_decimal("45.5", 0, RoundingMode.HALF_UP) == Decimal("46")

    assert round_decimal("42.5", 0, RoundingMode.HALF_EVEN) == Decimal("42")
    assert round_decimal("41.5", 0, RoundingMode.HALF_EVEN) == Decimal("42")
    assert round_decimal("42.1", 0, RoundingMode.UP) == Decimal("43")
    assert round_decimal("42.9", 0, RoundingMode.DOWN) == Decimal("42")


def test_grade_boundaries_and_exact_percentage():
    assert lookup_grade(Decimal("100"), TEST_7_TIER_BANDS) == "A1"
    assert lookup_grade(Decimal("91"), TEST_7_TIER_BANDS) == "A1"
    assert lookup_grade(Decimal("90.99"), TEST_7_TIER_BANDS) == "A2"
    assert lookup_grade(Decimal("81"), TEST_7_TIER_BANDS) == "A2"
    assert lookup_grade(Decimal("80.99"), TEST_7_TIER_BANDS) == "B1"
    assert lookup_grade(Decimal("71"), TEST_7_TIER_BANDS) == "B1"
    assert lookup_grade(Decimal("70.99"), TEST_7_TIER_BANDS) == "B2"
    assert lookup_grade(Decimal("61"), TEST_7_TIER_BANDS) == "B2"
    assert lookup_grade(Decimal("60.99"), TEST_7_TIER_BANDS) == "C1"
    assert lookup_grade(Decimal("51"), TEST_7_TIER_BANDS) == "C1"
    assert lookup_grade(Decimal("50.99"), TEST_7_TIER_BANDS) == "C2"
    assert lookup_grade(Decimal("41"), TEST_7_TIER_BANDS) == "C2"
    assert lookup_grade(Decimal("40.99"), TEST_7_TIER_BANDS) == "D"
    assert lookup_grade(Decimal("0"), TEST_7_TIER_BANDS) == "D"

    custom = [
        GradeBand("A", Decimal("75"), remark="Excellent"),
        GradeBand("B", Decimal("60"), remark="Very Good"),
        GradeBand("E", Decimal("0"), remark="Unsatisfactory", is_fail=True),
    ]
    band = lookup_grade_band(Decimal("75"), custom)
    assert band.grade == "A"
    assert band.remark == "Excellent"

    # Exact percentage 90.995% displays as 91.00% but grade is looked up on exact 90.995 -> A2
    cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("2000")),),
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    res = compute_subject({"MAIN": Decimal("1819.9")}, cfg)
    assert res.percentage == Decimal("91.00")
    assert res.grade == "A2"


def test_pass_fail_at_exact_35_percent():
    cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    pass_res = compute_subject({"MAIN": Decimal("35")}, cfg)
    assert pass_res.status == "PASS"
    assert pass_res.grade == "D"

    fail_res = compute_subject({"MAIN": Decimal("34.99")}, cfg)
    assert fail_res.status == "FAIL"
    assert fail_res.grade == "D"


def test_mark_statuses_absent_exempt_not_entered_and_part_flags():
    cfg = SubjectConfig(
        subject_id=1,
        components=(
            ComponentConfig("OR", Decimal("20"), include_in_total=True, include_in_pass=False),
            ComponentConfig("WR", Decimal("80"), pass_min=Decimal("28"), include_in_total=True, include_in_pass=True),
            ComponentConfig("BONUS", Decimal("10"), include_in_total=False, include_in_pass=False, is_required=False),
        ),
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )

    # ABSENT on WR -> counts 0, fails subject
    ab_res = compute_subject(
        {
            "OR": ComponentMarkInput(18, MARK_STATUS_ENTERED),
            "WR": ComponentMarkInput(None, MARK_STATUS_ABSENT),
        },
        cfg,
    )
    assert ab_res.marks_obtained == Decimal("18.00")
    assert ab_res.total_marks == Decimal("100.00")
    assert ab_res.status == "FAIL"

    # EXEMPT on OR -> removed from marks and max (80 total)
    ex_res = compute_subject(
        {
            "OR": ComponentMarkInput(None, MARK_STATUS_EXEMPT),
            "WR": ComponentMarkInput(60, MARK_STATUS_ENTERED),
            "BONUS": ComponentMarkInput(10, MARK_STATUS_ENTERED),
        },
        cfg,
    )
    assert ex_res.marks_obtained == Decimal("60.00")
    assert ex_res.total_marks == Decimal("80.00")
    assert ex_res.percentage == Decimal("75.00")
    assert ex_res.status == "PASS"

    # NOT_ENTERED on required WR -> INCOMPLETE
    ne_res = compute_subject(
        {
            "OR": ComponentMarkInput(18, MARK_STATUS_ENTERED),
            "WR": ComponentMarkInput(None, MARK_STATUS_NOT_ENTERED),
        },
        cfg,
    )
    assert ne_res.status == "INCOMPLETE"
    assert ne_res.grade is None


def test_grade_only_subject_and_marks_based_scale():
    marks_scale = GradingScaleConfig(
        id=2,
        name="Co-Scholastic",
        basis="MARKS",
        bands=(
            GradeBand("A", Decimal("40"), remark="Outstanding"),
            GradeBand("B", Decimal("25"), remark="Good"),
            GradeBand("C", Decimal("0"), remark="Needs Improvement"),
        ),
    )
    scored_cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        kind="SCORED",
        counts_in_total=True,
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    grade_only_cfg = SubjectConfig(
        subject_id=2,
        components=(ComponentConfig("ACT", Decimal("50")),),
        kind="GRADE_ONLY",
        counts_in_total=False,
        grade_scale=marks_scale,
    )
    s1 = compute_subject({"MAIN": 80}, scored_cfg)
    s2 = compute_subject({"ACT": 42}, grade_only_cfg)
    assert s2.grade == "A"
    assert s2.remark == "Outstanding"

    overall = compute_exam_overall(
        [s1, s2],
        ExamOverallConfig(grade_scale=TEST_7_TIER_SCALE),
    )
    # Only SCORED subject counts in overall totals
    assert overall.total_obtained == Decimal("80.00")
    assert overall.total_max == Decimal("100.00")
    assert overall.grade == "B1"


def test_derived_exam_methods_rounding_and_missing_policies():
    subj_cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    sr1 = compute_subject({"MAIN": 42}, subj_cfg)
    sr2 = compute_subject({"MAIN": 43}, subj_cfg)
    src1 = ExamSourceConfig(source_exam_id=1, source_exam_type_id=1, weight=Decimal("0.4"))
    src2 = ExamSourceConfig(source_exam_id=2, source_exam_type_id=2, weight=Decimal("0.6"))

    # AVERAGE_MARKS with 0-decimal HALF_UP: (42 + 43) / 2 = 42.5 -> 43
    ex_avg = ExamConfig(
        scheme_exam_id=3,
        exam_type_id=3,
        kind="DERIVED",
        method="AVERAGE_MARKS",
        subject_round_decimals=0,
        subject_round_mode=RoundingMode.HALF_UP,
    )
    avg_res = compute_derived_subject([(src1, sr1), (src2, sr2)], ex_avg, subj_cfg)
    assert avg_res.marks_obtained == Decimal("43")
    assert avg_res.total_marks == Decimal("100")

    # SUM_MARKS
    ex_sum = ExamConfig(scheme_exam_id=3, exam_type_id=3, kind="DERIVED", method="SUM_MARKS")
    assert compute_derived_subject([(src1, sr1), (src2, sr2)], ex_sum, subj_cfg).marks_obtained == Decimal("85.00")

    # WEIGHTED_PERCENT: 42*0.4 + 43*0.6 = 42.60
    ex_w = ExamConfig(scheme_exam_id=3, exam_type_id=3, kind="DERIVED", method="WEIGHTED_PERCENT")
    assert compute_derived_subject([(src1, sr1), (src2, sr2)], ex_w, subj_cfg).marks_obtained == Decimal("42.60")

    # NORMALIZED_AVERAGE to 50: (42/100*50 + 43/100*50)/2 = 21.25
    ex_norm = ExamConfig(
        scheme_exam_id=3, exam_type_id=3, kind="DERIVED", method="NORMALIZED_AVERAGE", normalize_to=Decimal("50")
    )
    norm_res = compute_derived_subject([(src1, sr1), (src2, sr2)], ex_norm, subj_cfg)
    assert norm_res.marks_obtained == Decimal("21.25")
    assert norm_res.total_marks == Decimal("50.00")

    # BEST_OF_N, MAX, LATEST
    assert compute_derived_subject(
        [(src1, sr1), (src2, sr2)],
        ExamConfig(3, 3, kind="DERIVED", method="BEST_OF_N", best_of_n=1),
        subj_cfg,
    ).marks_obtained == Decimal("43.00")
    assert compute_derived_subject(
        [(src1, sr1), (src2, sr2)],
        ExamConfig(3, 3, kind="DERIVED", method="MAX"),
        subj_cfg,
    ).marks_obtained == Decimal("43.00")
    assert compute_derived_subject(
        [(src1, sr1), (src2, sr2)],
        ExamConfig(3, 3, kind="DERIVED", method="LATEST"),
        subj_cfg,
    ).marks_obtained == Decimal("43.00")

    # missing_source_policy: BLOCK vs TREAT_AS_ZERO vs USE_AVAILABLE
    assert compute_derived_subject(
        [(src1, sr1), (src2, None)], ex_avg, subj_cfg, missing_source_policy="BLOCK"
    ).status == "INCOMPLETE"
    assert compute_derived_subject(
        [(src1, sr1), (src2, None)], ex_avg, subj_cfg, missing_source_policy="TREAT_AS_ZERO"
    ).marks_obtained == Decimal("21")
    assert compute_derived_subject(
        [(src1, sr1), (src2, None)], ex_avg, subj_cfg, missing_source_policy="USE_AVAILABLE"
    ).marks_obtained == Decimal("42")


def test_rank_ties_scope_basis_and_include_failed():
    cfg_pass = SubjectConfig(1, components=(ComponentConfig("M", Decimal("100")),), pass_percentage=Decimal("35"))
    cfg_fail = SubjectConfig(2, components=(ComponentConfig("M", Decimal("100")),), pass_percentage=Decimal("35"))

    def make_overall(m1: int, m2: int):
        return compute_exam_overall(
            [
                compute_subject({"M": Decimal(m1)}, cfg_pass),
                compute_subject({"M": Decimal(m2)}, cfg_fail),
            ],
            ExamOverallConfig(grade_scale=TEST_7_TIER_SCALE),
        )

    entries = [
        StudentOverallEntry(1, make_overall(90, 90), section_id=10),  # 90% PASS -> Rank 1
        StudentOverallEntry(2, make_overall(80, 80), section_id=10),  # 80% PASS -> Rank 2
        StudentOverallEntry(3, make_overall(100, 60), section_id=20), # 80% PASS -> Rank 2 (STANDARD)
        StudentOverallEntry(4, make_overall(90, 20), section_id=10),  # 55% FAIL -> Rank 4
    ]
    assert compute_rank(entries, RankConfig(rank_scope="STANDARD", rank_include_failed=True)) == {
        1: 1, 2: 2, 3: 2, 4: 4
    }
    assert compute_rank(entries, RankConfig(rank_scope="SECTION", rank_include_failed=False)) == {
        1: 1, 2: 2, 3: 1, 4: None
    }


@pytest.mark.asyncio
async def test_scheme_loader_and_api_excel_export_parity(
    db: AsyncSession,
    async_client,
):
    admin = Teacher(
        teacher_id="ADM999",
        name="Admin",
        email="adm999@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    db.add(admin)
    await db.flush()

    klass = SchoolClass(class_name="5", division="A")
    db.add(klass)
    await db.flush()

    s1 = Subject(subject_name="English", code="ENG5")
    s2 = Subject(subject_name="Math", code="MAT5")
    db.add_all([s1, s2])
    await db.flush()

    await db.execute(
        insert(class_subjects).values(
            [
                {"class_id": klass.id, "subject_id": s1.id},
                {"class_id": klass.id, "subject_id": s2.id},
            ]
        )
    )

    exam = ExamType(name="Unit 1")
    db.add(exam)
    await db.flush()

    scale = GradingScale(name="Std 5 Scale", basis="PERCENT")
    db.add(scale)
    await db.flush()
    for idx, b in enumerate(TEST_7_TIER_BANDS):
        db.add(OrmGradeBand(scale_id=scale.id, grade=b.grade, min_value=b.min_value, sort_order=idx))

    acad_year = get_current_academic_year()
    scheme = ResultScheme(
        class_name="5",
        academic_year=acad_year,
        version=1,
        status="ACTIVE",
        overall_scale_id=scale.id,
        pass_percent=Decimal("35"),
    )
    db.add(scheme)
    await db.flush()

    se = SchemeExam(scheme_id=scheme.id, exam_type_id=exam.id, kind="DIRECT", display_order=1)
    db.add(se)
    await db.flush()

    for s in (s1, s2):
        db.add(SchemeSubject(scheme_id=scheme.id, subject_id=s.id, kind="SCORED"))
        db.add(SchemeComponent(scheme_exam_id=se.id, subject_id=s.id, code="MAIN", display_label="Main", max_marks=Decimal("50")))
        db.add(
            SubjectExamComponent(
                class_name=klass.class_name,
                subject_id=s.id,
                exam_type_id=exam.id,
                component_code="MAIN",
                display_label="Main",
                max_marks=Decimal("50"),
                display_order=1,
            )
        )

    st1 = Student(roll_no="A-1", name="Alpha", class_id=klass.id)
    st2 = Student(roll_no="2", name="Beta", class_id=klass.id)
    db.add_all([st1, st2])
    await db.commit()

    # Verify scheme_loader caches per request
    loaded1 = await load_active_scheme(db, "5", acad_year)
    loaded2 = await load_active_scheme(db, "5", acad_year)
    assert loaded1 is not None and loaded1 is loaded2

    await create_result_batch_with_components(
        db,
        [
            ResultCreateWithComponents(
                student_id=st1.id,
                subject_id=s1.id,
                exam_type_id=exam.id,
                components=[ResultComponentEntry(component_code="MAIN", marks_obtained=45)],
            ),
            ResultCreateWithComponents(
                student_id=st2.id,
                subject_id=s1.id,
                exam_type_id=exam.id,
                components=[ResultComponentEntry(component_code="MAIN", marks_obtained=40)],
            ),
            ResultCreateWithComponents(
                student_id=st2.id,
                subject_id=s2.id,
                exam_type_id=exam.id,
                components=[ResultComponentEntry(component_code="MAIN", marks_obtained=15)],
            ),
        ],
        admin.id,
        is_admin=True,
    )

    eng_s1 = compute_subject(
        {"MAIN": 40},
        SubjectConfig(s1.id, components=(ComponentConfig("MAIN", Decimal("50")),), pass_percentage=Decimal("35"), grade_scale=TEST_7_TIER_SCALE),
    )
    eng_s2 = compute_subject(
        {"MAIN": 15},
        SubjectConfig(s2.id, components=(ComponentConfig("MAIN", Decimal("50")),), pass_percentage=Decimal("35"), grade_scale=TEST_7_TIER_SCALE),
    )
    eng_ov = compute_exam_overall([eng_s1, eng_s2], ExamOverallConfig(grade_scale=TEST_7_TIER_SCALE))

    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        api_res = await async_client.get(f"/api/v1/admin/results/class/{klass.id}/exam/{exam.id}")
        assert api_res.status_code == 200, api_res.text
        data = api_res.json()

        by_id = {s["student_id"]: s for s in data["students"]}
        assert by_id[st1.id]["total_obtained"] == 45.0
        assert by_id[st1.id]["total_max"] == 100.0
        assert by_id[st1.id]["result_status"] == "INCOMPLETE"
        assert by_id[st1.id]["grade"] is None
        assert by_id[st1.id]["rank"] is None

        assert by_id[st2.id]["total_obtained"] == float(eng_ov.total_obtained)
        assert by_id[st2.id]["total_max"] == float(eng_ov.total_max)
        assert by_id[st2.id]["percentage"] == float(eng_ov.percentage)
        assert by_id[st2.id]["grade"] == eng_ov.grade
        assert by_id[st2.id]["result_status"] == eng_ov.result_status == "FAIL"
        assert by_id[st2.id]["rank"] == 1

        exp_res = await async_client.get(f"/api/v1/admin/results/export?class_id={klass.id}&exam_type_id={exam.id}&format=excel")
        assert exp_res.status_code == 200, exp_res.text
        wb = openpyxl.load_workbook(BytesIO(exp_res.content))
        ws = wb.active

        assert str(ws.cell(row=5, column=1).value) == "2"
        max_col = ws.max_column
        assert float(ws.cell(row=5, column=max_col - 3).value) == float(eng_ov.total_obtained)
        assert float(ws.cell(row=5, column=max_col - 2).value) == float(eng_ov.percentage)
        assert ws.cell(row=5, column=max_col - 1).value == eng_ov.grade
        assert ws.cell(row=5, column=max_col).value == eng_ov.result_status
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_absolute_pass_marks_and_counts_in_pass_false():
    # (c) Absolute minimums: 13 fails, 14 passes; 21 fails, 22 passes
    cfg_14 = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        pass_marks=Decimal("14"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    assert compute_subject({"MAIN": 13}, cfg_14).status == "FAIL"
    assert compute_subject({"MAIN": 14}, cfg_14).status == "PASS"

    cfg_22 = SubjectConfig(
        subject_id=2,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        pass_marks=Decimal("22"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    assert compute_subject({"MAIN": 21}, cfg_22).status == "FAIL"
    assert compute_subject({"MAIN": 22}, cfg_22).status == "PASS"

    # (d) counts_in_pass=False: Art 10/100 counts in total, but student passes
    math_cfg = SubjectConfig(
        subject_id=3,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    art_cfg = SubjectConfig(
        subject_id=4,
        components=(ComponentConfig("MAIN", Decimal("100")),),
        counts_in_total=True,
        counts_in_pass=False,
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    sr_math = compute_subject({"MAIN": 80}, math_cfg)
    sr_art = compute_subject({"MAIN": 10}, art_cfg)
    assert sr_art.status == "PASS"

    ov = compute_exam_overall([sr_math, sr_art], ExamOverallConfig(grade_scale=TEST_7_TIER_SCALE))
    assert ov.total_obtained == Decimal("90.00")
    assert ov.total_max == Decimal("200.00")
    assert ov.percentage == Decimal("45.00")
    assert ov.result_status == "PASS"


def test_component_subset_std2_pat_and_pat_scale():
    from app.services.result_engine import (
        ExamOverallResult,
        SchemeConfig,
        compute_component_subset_subject,
        final_result,
    )

    # (b) PAT scale: 35 -> E1, 15 -> E2, 40.5 -> D
    pat_scale = GradingScaleConfig(
        id=10,
        name="PAT Scale",
        basis="PERCENT",
        bands=(
            GradeBand("A1", Decimal("91")),
            GradeBand("A2", Decimal("81")),
            GradeBand("B1", Decimal("71")),
            GradeBand("B2", Decimal("61")),
            GradeBand("C1", Decimal("51")),
            GradeBand("C2", Decimal("41")),
            GradeBand("D", Decimal("36")),
            GradeBand("E1", Decimal("21")),
            GradeBand("E2", Decimal("0"), is_fail=True),
        ),
    )
    assert lookup_grade(Decimal("35"), pat_scale.bands) == "E1"
    assert lookup_grade(Decimal("15"), pat_scale.bands) == "E2"
    assert lookup_grade(Decimal("40.5"), pat_scale.bands) == "D"

    source_comps = (
        ComponentConfig("AKARIK", Decimal("20")),
        ComponentConfig("ORAL", Decimal("10")),
        ComponentConfig("WRITTEN", Decimal("20")),
    )
    pat_exam = ExamConfig(
        scheme_exam_id=2,
        exam_type_id=2,
        kind="DERIVED",
        method="COMPONENT_SUBSET",
        component_filter=("ORAL", "WRITTEN"),
        grade_scale=pat_scale,
        pass_marks=Decimal("18"),
        is_final=True,
    )
    subj_cfgs = [SubjectConfig(subject_id=i, components=source_comps) for i in (1, 2, 3)]

    # Std 2 PAT: 9+20=29, 23, 28 -> 80/90 = 88.89%, grade A2, PASS
    sr1 = compute_component_subset_subject({"AKARIK": 15, "ORAL": 9, "WRITTEN": 20}, source_comps, pat_exam, subj_cfgs[0])
    sr2 = compute_component_subset_subject({"AKARIK": 15, "ORAL": 8, "WRITTEN": 15}, source_comps, pat_exam, subj_cfgs[1])
    sr3 = compute_component_subset_subject({"AKARIK": 15, "ORAL": 9, "WRITTEN": 19}, source_comps, pat_exam, subj_cfgs[2])

    assert sr1.marks_obtained == Decimal("29.00")
    assert sr1.total_marks == Decimal("30.00")

    ov = compute_exam_overall([sr1, sr2, sr3], ExamOverallConfig(grade_scale=pat_scale))
    assert ov.total_obtained == Decimal("80.00")
    assert ov.total_max == Decimal("90.00")
    assert ov.percentage == Decimal("88.89")
    assert ov.grade == "A2"
    assert ov.result_status == "PASS"

    # Subject with 17 marks fails (pass_marks=18)
    sr_fail = compute_component_subset_subject({"ORAL": 7, "WRITTEN": 10}, source_comps, pat_exam, subj_cfgs[0])
    assert sr_fail.marks_obtained == Decimal("17.00")
    assert sr_fail.status == "FAIL"

    # final_result selects is_final=True exam
    scheme = SchemeConfig(
        id=1,
        class_name="2",
        academic_year="2026-27",
        version=1,
        name="Std 2",
        status="ACTIVE",
        overall_scale=pat_scale,
        pass_percent=Decimal("35"),
        exams=(
            ExamConfig(scheme_exam_id=1, exam_type_id=1, kind="DIRECT", is_final=False),
            pat_exam,
        ),
    )
    assert final_result(scheme, {1: ExamOverallResult(Decimal("10"), Decimal("100"), Decimal("10"), Decimal("10"), "E2", "FAIL"), 2: ov}) == ov


def test_slot_resolution_and_legacy_baseline_unchanged():
    from app.services.result_engine import resolve_student_subjects

    s_mar = SubjectConfig(subject_id=1, display_order=1)
    s_hin = SubjectConfig(subject_id=2, slot_code="SECOND_LANG", display_order=2)
    s_san = SubjectConfig(subject_id=3, slot_code="SECOND_LANG", display_order=3)

    # 1. Explicit enrollment selects Hindi
    res1, err1 = resolve_student_subjects([s_mar, s_hin, s_san], enrolled_subject_ids=[2], division_subject_ids=[1, 2, 3])
    assert err1 is None
    assert [s.subject_id for s in res1] == [1, 2]

    # 2. No enrollment, single subject in division selects Sanskrit
    res2, err2 = resolve_student_subjects([s_mar, s_hin, s_san], enrolled_subject_ids=[], division_subject_ids=[1, 3])
    assert err2 is None
    assert [s.subject_id for s in res2] == [1, 3]

    # 3. No enrollment, both in division -> INCOMPLETE with clear reason
    _, err3 = resolve_student_subjects([s_mar, s_hin, s_san], enrolled_subject_ids=[], division_subject_ids=[1, 2, 3])
    assert err3 is not None and "SECOND_LANG" in err3

    # (a) Rulebook with none of the new fields gives identical results to before
    base_cfg = SubjectConfig(
        subject_id=1,
        components=(ComponentConfig("MAIN", Decimal("50")),),
        pass_percentage=Decimal("35"),
        grade_scale=TEST_7_TIER_SCALE,
    )
    base_sr = compute_subject({"MAIN": 40}, base_cfg)
    assert base_sr.marks_obtained == Decimal("40.00")
    assert base_sr.percentage == Decimal("80.00")
    assert base_sr.grade == "B1"
    assert base_sr.status == "PASS"
