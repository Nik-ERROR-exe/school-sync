"""Golden test for Std 9 rulebook and IX_2025-26__Final.xlsx."""
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exam_type import ExamType
from app.models.result import Result
from app.models.result_component import ResultComponent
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
from app.models.teacher import Teacher
from app.services.result_service import compute_class_exam_results

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "IX_2025-26__Final.xlsx"

# Known manual overrides in IX_2025-26__Final.xlsx where the school typed
# values directly over Excel formulas:
EXPECTED_OVERRIDES = [
    ("9A", "Annual", 17, "Manual value typed over formula in school workbook"),
    ("9A", "Annual", 19, "Manual value typed over formula in school workbook"),
    ("9B", "Annual", 36, "Manual value typed over formula in school workbook"),
]


async def _seed_std9_scheme(db: AsyncSession):
    teacher = Teacher(
        teacher_id="ADM_STD9",
        name="Admin",
        email="std9admin@school.edu",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    db.add(teacher)
    await db.flush()

    scale = GradingScale(name="Std 9 Scale", basis="PERCENT")
    db.add(scale)
    await db.flush()

    bands = [
        ("A", Decimal("75"), "Excellent", False, 1),
        ("B", Decimal("60"), "Very Good", False, 2),
        ("C", Decimal("50"), "Good", False, 3),
        ("D", Decimal("35"), "Average", False, 4),
        ("E", Decimal("0"), "Unsatisfactory", True, 5),
    ]
    for grade, min_val, remark, is_fail, order in bands:
        db.add(
            OrmGradeBand(
                scale_id=scale.id,
                grade=grade,
                min_value=min_val,
                remark=remark,
                is_fail=is_fail,
                sort_order=order,
            )
        )

    sem1 = ExamType(name="Sem I", category="SEMESTER")
    sem2 = ExamType(name="Sem II", category="SEMESTER")
    annual = ExamType(name="Annual", category="SEMESTER")
    db.add_all([sem1, sem2, annual])
    await db.flush()

    scheme = ResultScheme(
        class_name="9",
        academic_year="2025-26",
        version=1,
        name="Std 9 2025-26",
        status="ACTIVE",
        overall_scale_id=scale.id,
        pass_percent=Decimal("35"),
        percent_decimals=2,
        rounding_mode="HALF_UP",
        rank_scope="SECTION",
        rank_basis="PERCENT",
        rank_include_failed=True,
        missing_source_policy="TREAT_AS_ZERO",
    )
    db.add(scheme)
    await db.flush()

    se_sem1 = SchemeExam(scheme_id=scheme.id, exam_type_id=sem1.id, kind="DIRECT", display_order=1)
    se_sem2 = SchemeExam(scheme_id=scheme.id, exam_type_id=sem2.id, kind="DIRECT", display_order=2)
    se_ann = SchemeExam(
        scheme_id=scheme.id,
        exam_type_id=annual.id,
        kind="DERIVED",
        display_order=3,
        method="AVERAGE_MARKS",
        subject_round_decimals=0,
        subject_round_mode="HALF_UP",
    )
    db.add_all([se_sem1, se_sem2, se_ann])
    await db.flush()

    db.add_all([
        SchemeExamSource(derived_exam_id=se_ann.id, source_exam_id=se_sem1.id),
        SchemeExamSource(derived_exam_id=se_ann.id, source_exam_id=se_sem2.id),
    ])

    subjects_spec = [
        ("Marathi", "MAR9", [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        ("Hindi", "HIN9", [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        ("English", "ENG9", [("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)]),
        ("Mathematics", "MAT9", [("ORAL", "Oral", 20), ("MATH_I", "Maths I", 40), ("MATH_II", "Maths II", 40)]),
        ("Science", "SCI9", [("ORAL", "Oral", 20), ("SCI_I", "Sci I", 40), ("SCI_II", "Sci II", 40)]),
        ("Social Science", "SOC9", [("ORAL_HIST", "Oral Hist", 10), ("HISTORY", "History", 40), ("ORAL_GEO", "Oral Geo", 10), ("GEOGRAPHY", "Geography", 40)]),
    ]
    subj_objs: dict[str, Subject] = {}
    for idx, (name, code, comps) in enumerate(subjects_spec, start=1):
        subj = Subject(subject_name=name, code=code)
        db.add(subj)
        await db.flush()
        subj_objs[code] = subj
        db.add(SchemeSubject(scheme_id=scheme.id, subject_id=subj.id, kind="SCORED", display_order=idx))
        for se in (se_sem1, se_sem2):
            for c_idx, (c_code, c_label, c_max) in enumerate(comps, start=1):
                db.add(
                    SchemeComponent(
                        scheme_exam_id=se.id,
                        subject_id=subj.id,
                        code=c_code,
                        display_label=c_label,
                        max_marks=Decimal(c_max),
                        display_order=c_idx,
                    )
                )

    return teacher, sem1, sem2, annual, subj_objs


@pytest.mark.asyncio
async def test_std9_annual_rulebook_computation(db: AsyncSession):
    """Verify Std 9 Annual (AVERAGE_MARKS of Sem I & Sem II, 0-dec HALF_UP per subject)
    produces 241 total, 40.17%, grade D for a 600-max student."""
    teacher, sem1, sem2, annual, subjs = await _seed_std9_scheme(db)

    klass = SchoolClass(class_name="9", division="A")
    db.add(klass)
    await db.flush()

    await db.execute(
        insert(class_subjects).values(
            [{"class_id": klass.id, "subject_id": s.id} for s in subjs.values()]
        )
    )
    student = Student(roll_no="1", name="Student 1", class_id=klass.id)
    db.add(student)
    await db.flush()

    # Sem I and Sem II totals per subject whose 0-dec HALF_UP averages sum to 241/600 (40.17%, Grade D)
    # 40+41 -> 40.5 -> 41; 40+40 -> 40; 40+40 -> 40; 40+40 -> 40; 40+40 -> 40; 40+40 -> 40 => 241
    sem_marks = {
        sem1.id: {"MAR9": 40, "HIN9": 40, "ENG9": 40, "MAT9": 40, "SCI9": 40, "SOC9": 40},
        sem2.id: {"MAR9": 41, "HIN9": 40, "ENG9": 40, "MAT9": 40, "SCI9": 40, "SOC9": 40},
    }
    first_comp = {
        "MAR9": "WRITTEN",
        "HIN9": "WRITTEN",
        "ENG9": "WRITTEN",
        "MAT9": "MATH_I",
        "SCI9": "SCI_I",
        "SOC9": "HISTORY",
    }
    all_comps = {
        "MAR9": ["ORAL", "WRITTEN"],
        "HIN9": ["ORAL", "WRITTEN"],
        "ENG9": ["ORAL", "WRITTEN"],
        "MAT9": ["ORAL", "MATH_I", "MATH_II"],
        "SCI9": ["ORAL", "SCI_I", "SCI_II"],
        "SOC9": ["ORAL_HIST", "HISTORY", "ORAL_GEO", "GEOGRAPHY"],
    }

    for ex_id, subj_map in sem_marks.items():
        for code, val in subj_map.items():
            s = subjs[code]
            res = Result(
                student_id=student.id,
                subject_id=s.id,
                exam_type_id=ex_id,
                class_id=klass.id,
                marks_obtained=Decimal(val),
                total_marks=Decimal("100"),
                academic_year="2025-26",
                status="approved",
                submitted_by_id=teacher.id,
            )
            db.add(res)
            await db.flush()
            for c_code in all_comps[code]:
                c_val = Decimal(val) if c_code == first_comp[code] else Decimal("0")
                db.add(ResultComponent(result_id=res.id, component_code=c_code, marks_obtained=c_val))

    await db.commit()

    comp = await compute_class_exam_results(db, klass.id, annual.id, academic_year="2025-26")
    ov = comp.overall_results[student.id]
    assert ov.total_obtained == Decimal("241")
    assert ov.total_max == Decimal("600")
    assert ov.percentage == Decimal("40.17")
    assert ov.grade == "D"
    assert ov.result_status == "PASS"


@pytest.mark.skipif(
    not FIXTURE_PATH.exists(),
    reason="Copy IX_2025-26__Final.xlsx to backend/tests/fixtures/IX_2025-26__Final.xlsx to run golden Excel verification.",
)
@pytest.mark.asyncio
async def test_golden_std9_excel_workbook(db: AsyncSession):
    from collections import defaultdict
    import openpyxl
    from sqlalchemy import select

    wb = openpyxl.load_workbook(FIXTURE_PATH, data_only=True)
    teacher, sem1, sem2, annual, subjs = await _seed_std9_scheme(db)

    # Add Sanskrit for 9B and 9C (shares the same component structure as Hindi)
    sanskrit = Subject(subject_name="Sanskrit", code="SAN9")
    db.add(sanskrit)
    await db.flush()
    subjs["SAN9"] = sanskrit

    scheme_exams = (await db.scalars(select(SchemeExam).where(SchemeExam.exam_type_id.in_([sem1.id, sem2.id])))).all()
    scheme_id = scheme_exams[0].scheme_id
    db.add(SchemeSubject(scheme_id=scheme_id, subject_id=sanskrit.id, kind="SCORED", display_order=2))
    for se in scheme_exams:
        for c_idx, (c_code, c_label, c_max) in enumerate([("ORAL", "Oral", 20), ("WRITTEN", "Written", 80)], start=1):
            db.add(
                SchemeComponent(
                    scheme_exam_id=se.id,
                    subject_id=sanskrit.id,
                    code=c_code,
                    display_label=c_label,
                    max_marks=Decimal(c_max),
                    display_order=c_idx,
                )
            )
    await db.commit()
    subj_ids = {code: s.id for code, s in subjs.items()}
    teacher_id = teacher.id
    sem1_id = sem1.id
    sem2_id = sem2.id
    annual_id = annual.id
    db.expire_all()
    db.info.pop("_result_scheme_cache", None)

    override_rows = {(sec, row) for sec, ex, row, _ in EXPECTED_OVERRIDES if ex == "Annual"}

    def _parse_mark(val):
        # Excel cannot tell absent from not entered: SUM counts blank cells as 0.
        if val is None or (isinstance(val, str) and val.strip() == ""):
            return Decimal("0"), "ABSENT"
        if isinstance(val, str) and val.strip().upper() in ("AB", "ABSENT", "A"):
            return Decimal("0"), "ABSENT"
        return Decimal(str(val)), "ENTERED"

    def _norm_grade(val):
        return str(val).strip() if val is not None else None

    def _norm_result(val):
        if val is None:
            return None
        s = str(val).strip().upper()
        return "PASS" if s == "P" else ("FAIL" if s == "F" else s)

    def _find_summary_cols(ws):
        headers = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(2, c).value
            if v is not None:
                headers[str(v).strip().lower()] = c
        return headers

    # (section, sheet_name, field) -> list of (roll, excel_val, engine_val)
    mismatches: dict[tuple[str, str, str], list[tuple[int, object, object]]] = defaultdict(list)

    def _record(section: str, sheet: str, field: str, roll: int, excel_val: object, engine_val: object) -> None:
        mismatches[(section, sheet, field)].append((roll, excel_val, engine_val))

    sections = [
        ("9A", "A", "HIN9"),
        ("9B", "B", "SAN9"),
        ("9C", "C", "SAN9"),
    ]

    for sec_label, div, lang2_code in sections:
        klass = SchoolClass(class_name="9", division=div)
        db.add(klass)
        await db.flush()

        sec_subj_codes = ["MAR9", lang2_code, "ENG9", "MAT9", "SCI9", "SOC9"]
        await db.execute(
            insert(class_subjects).values(
                [{"class_id": klass.id, "subject_id": subj_ids[c]} for c in sec_subj_codes]
            )
        )

        sem_subj_cols = [
            ("MAR9", [("ORAL", 3), ("WRITTEN", 4)], 5),
            (lang2_code, [("ORAL", 6), ("WRITTEN", 7)], 8),
            ("ENG9", [("ORAL", 9), ("WRITTEN", 10)], 11),
            ("MAT9", [("ORAL", 12), ("MATH_I", 13), ("MATH_II", 14)], 15),
            ("SCI9", [("ORAL", 16), ("SCI_I", 17), ("SCI_II", 18)], 19),
            ("SOC9", [("ORAL_HIST", 20), ("HISTORY", 21), ("ORAL_GEO", 22), ("GEOGRAPHY", 23)], 24),
        ]

        students_by_roll: dict[int, Student] = {}
        sem_sheets = [
            (sem1_id, "Sem I", wb[f"Sem I 9 {div}"]),
            (sem2_id, "Sem II", wb[f"Sem II 9 {div}"]),
        ]

        for _, _, ws in sem_sheets:
            for r in range(4, ws.max_row + 1):
                roll_val = ws.cell(r, 1).value
                if not isinstance(roll_val, (int, float)) or roll_val is None:
                    continue
                roll_int = int(roll_val)
                if roll_int not in students_by_roll:
                    name = str(ws.cell(r, 2).value or f"Student {roll_int}").strip()
                    stu = Student(roll_no=str(roll_int), name=name, class_id=klass.id)
                    db.add(stu)
                    await db.flush()
                    students_by_roll[roll_int] = stu

        for ex_id, _, ws in sem_sheets:
            for r in range(4, ws.max_row + 1):
                roll_val = ws.cell(r, 1).value
                if not isinstance(roll_val, (int, float)) or roll_val is None:
                    continue
                stu = students_by_roll[int(roll_val)]
                for s_code, comp_cols, _ in sem_subj_cols:
                    res = Result(
                        student_id=stu.id,
                        subject_id=subj_ids[s_code],
                        exam_type_id=ex_id,
                        class_id=klass.id,
                        marks_obtained=Decimal("0"),
                        total_marks=Decimal("100"),
                        status="approved",
                        submitted_by_id=teacher_id,
                    )
                    db.add(res)
                    await db.flush()
                    for c_code, col_idx in comp_cols:
                        m_val, m_status = _parse_mark(ws.cell(r, col_idx).value)
                        db.add(
                            ResultComponent(
                                result_id=res.id,
                                component_code=c_code,
                                marks_obtained=m_val,
                                mark_status=m_status,
                            )
                        )
        await db.commit()

        # Compare Sem I & Sem II
        for ex_id, ex_name, ws in sem_sheets:
            comp = await compute_class_exam_results(db, klass.id, ex_id, academic_year="2025-26")
            for r in range(4, ws.max_row + 1):
                roll_val = ws.cell(r, 1).value
                if not isinstance(roll_val, (int, float)) or roll_val is None:
                    continue
                roll_int = int(roll_val)
                stu = students_by_roll[roll_int]

                for s_code, _, total_col in sem_subj_cols:
                    xl_sub = ws.cell(r, total_col).value
                    sr = comp.subject_results[(stu.id, subj_ids[s_code])]
                    if xl_sub is not None and sr.marks_obtained != Decimal(str(xl_sub)):
                        _record(sec_label, ex_name, f"{s_code}_total", roll_int, xl_sub, sr.marks_obtained)

                ov = comp.overall_results[stu.id]
                rk = comp.ranks.get(stu.id)
                xl_gt = ws.cell(r, 31).value
                xl_pct = ws.cell(r, 32).value
                xl_grd = _norm_grade(ws.cell(r, 33).value)
                xl_res = _norm_result(ws.cell(r, 34).value)
                xl_rk = ws.cell(r, 35).value

                if xl_gt is not None and ov.total_obtained != Decimal(str(xl_gt)):
                    _record(sec_label, ex_name, "grand_total", roll_int, xl_gt, ov.total_obtained)
                if xl_pct is not None and ov.percentage is not None:
                    if abs(float(ov.percentage) - float(xl_pct)) > 0.01:
                        _record(sec_label, ex_name, "percentage", roll_int, xl_pct, ov.percentage)
                if xl_grd != ov.grade:
                    _record(sec_label, ex_name, "grade", roll_int, xl_grd, ov.grade)
                if xl_res != ov.result_status:
                    _record(sec_label, ex_name, "result", roll_int, xl_res, ov.result_status)
                if xl_rk is not None and rk != int(xl_rk):
                    _record(sec_label, ex_name, "rank", roll_int, xl_rk, rk)

        # Compare Annual (Summary)
        ann_comp = await compute_class_exam_results(db, klass.id, annual_id, academic_year="2025-26")
        ws_sum = wb[f"9 {div} Summary"]
        sum_hdr = _find_summary_cols(ws_sum)
        sum_subj_cols = [
            ("MAR9", 3),
            (lang2_code, 4),
            ("ENG9", 5),
            ("MAT9", 6),
            ("SCI9", 7),
            ("SOC9", 8),
        ]
        gt_col = sum_hdr["grand total"]
        pct_col = sum_hdr["percentage"]
        grd_col = sum_hdr["grade"]
        rk_col = sum_hdr["rank"]

        for r in range(4, ws_sum.max_row + 1):
            roll_val = ws_sum.cell(r, 1).value
            if not isinstance(roll_val, (int, float)) or roll_val is None:
                continue
            if (sec_label, r) in override_rows:
                continue
            roll_int = int(roll_val)
            stu = students_by_roll.get(roll_int)
            if stu is None:
                _record(sec_label, "Summary", "missing_student", roll_int, f"row {r}", None)
                continue

            for s_code, col_idx in sum_subj_cols:
                xl_avg = ws_sum.cell(r, col_idx).value
                sr = ann_comp.subject_results[(stu.id, subj_ids[s_code])]
                if xl_avg is not None and sr.marks_obtained != Decimal(str(xl_avg)):
                    _record(sec_label, "Summary", f"{s_code}_avg", roll_int, xl_avg, sr.marks_obtained)

            ov = ann_comp.overall_results[stu.id]
            rk = ann_comp.ranks.get(stu.id)
            xl_gt = ws_sum.cell(r, gt_col).value
            xl_pct = ws_sum.cell(r, pct_col).value
            xl_grd = _norm_grade(ws_sum.cell(r, grd_col).value)
            xl_rk = ws_sum.cell(r, rk_col).value

            if xl_gt is not None and ov.total_obtained != Decimal(str(xl_gt)):
                _record(sec_label, "Summary", "grand_total", roll_int, xl_gt, ov.total_obtained)
            if xl_pct is not None and ov.percentage is not None:
                if abs(float(ov.percentage) - float(xl_pct)) > 0.01:
                    _record(sec_label, "Summary", "percentage", roll_int, xl_pct, ov.percentage)
            if xl_grd != ov.grade:
                _record(sec_label, "Summary", "grade", roll_int, xl_grd, ov.grade)
            if xl_rk is not None and rk != int(xl_rk):
                _record(sec_label, "Summary", "rank", roll_int, xl_rk, rk)

    report_path = Path(__file__).resolve().parent / "golden_report.txt"
    total_count = sum(len(v) for v in mismatches.values())
    lines = [f"Total mismatches: {total_count}", ""]
    for (section, sheet, field), items in sorted(mismatches.items()):
        lines.append(f"[{section} | {sheet}] {field}: {len(items)} mismatch(es)")
        for roll, xl_v, eng_v in items[:5]:
            lines.append(f"  roll={roll}: excel={xl_v!r} engine={eng_v!r}")
    report_path.write_text("\n".join(lines), encoding="utf-8")

    summary_lines = [
        f"{sec} | {sht} | {fld}: {len(items)}"
        for (sec, sht, fld), items in sorted(mismatches.items())
    ]
    assert total_count == 0, (
        f"Found {total_count} mismatch(es) (see {report_path}):\n" + "\n".join(summary_lines)
    )
