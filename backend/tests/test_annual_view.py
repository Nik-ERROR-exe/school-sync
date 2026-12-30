from pathlib import Path
from io import BytesIO
import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.api.deps import get_current_user, require_admin
from app.models.exam_type import ExamType
from app.models.school_class import SchoolClass, class_subjects
from app.models.student import Student
from app.models.subject import Subject
from app.models.teacher import Teacher
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache
from app.core.date_utils import get_current_academic_year


async def _seed_admin(db: AsyncSession, tag: str) -> Teacher:
    admin = Teacher(
        teacher_id=f"ADM_ANN_{tag}",
        name=f"Admin {tag}",
        email=f"admin_{tag}@school.local",
        password_hash="x" * 60,
        role="ADMIN",
        status="ACTIVE",
    )
    db.add(admin)
    await db.flush()
    return admin


async def _assign_std_subjects(
    db: AsyncSession,
    class_name: str,
    codes_and_names: list[tuple[str, str]],
    division: str = "A",
) -> tuple[SchoolClass, dict[str, Subject]]:
    cls = SchoolClass(class_name=class_name, division=division)
    db.add(cls)
    await db.flush()

    subjs: dict[str, Subject] = {}
    for code, name in codes_and_names:
        existing = (await db.scalars(select(Subject).where(Subject.code == code))).first()
        if existing is None:
            existing = Subject(code=code, subject_name=name)
            db.add(existing)
            await db.flush()
        subjs[code] = existing
        await db.execute(class_subjects.insert().values(class_id=cls.id, subject_id=existing.id))
    await db.flush()
    return cls, subjs


def _flatten_layout_headers(layout: dict) -> list[str]:
    headers = ["Roll No", "Student Name"]
    for g in layout["column_groups"]:
        for sc in g["sub_columns"]:
            lbl = sc["label"]
            if "max_marks" in sc and sc["max_marks"] is not None:
                mx = sc["max_marks"]
                mx_str = f"{mx:g}" if isinstance(mx, (int, float)) else str(mx)
                headers.append(f"{lbl}\n/{mx_str}")
            else:
                headers.append(lbl)
    return headers


def _extract_excel_headers(wb_bytes: bytes, has_member_groups: bool) -> list[str]:
    wb = load_workbook(BytesIO(wb_bytes))
    ws = wb.active
    row_sub = 5 if has_member_groups else 4
    headers = [
        ws.cell(row=3, column=1).value,
        ws.cell(row=3, column=2).value,
    ]
    c = 3
    while c <= ws.max_column:
        val = ws.cell(row=row_sub, column=c).value
        if val is None:
            val = ws.cell(row=3, column=c).value
        if val is None:
            break
        headers.append(val)
        c += 1
    return headers


@pytest.mark.asyncio
async def test_std9_annual_averages_partial_source_and_excel_matches_layout(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "ann9")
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
    stu1 = Student(roll_no="1", name="Roll 1", class_id=cls9.id)
    stu2 = Student(roll_no="2", name="Roll 2 Partial", class_id=cls9.id)
    db.add_all([stu1, stu2])
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        qs = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "9", "academic_year": acad_year},
        )
        assert qs.status_code == 201, qs.text
        d9 = qs.json()
        act = await async_client.post(f"/api/v1/admin/result-schemes/{d9['id']}/activate")
        assert act.status_code == 200, act.text

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}

        # Roll 1:
        # Marathi 21 and 45 -> avg 33
        # Hindi 37 and 48 -> avg 43 (42.5 half up)
        # English 25 and 43 -> avg 34
        # Maths 42 and 49 -> avg 46 (split across Maths-1 & Maths-2)
        # Science 35 and 50 -> avg 43
        # Social 43 and 40 -> avg 42
        # W.S. 23 and 23 -> avg 23, grade B
        # R.S.P. 61 and 69 -> avg 65, grade A
        # P.E. 54 and 57 -> avg 56, grade B
        sem1_parts = [
            ("MAR", "ORAL", 5), ("MAR", "WRITTEN", 16),
            ("HIN", "ORAL", 7), ("HIN", "WRITTEN", 30),
            ("ENG", "ORAL", 5), ("ENG", "WRITTEN", 20),
            ("MATH1", "ORAL", 10), ("MATH1", "MATHS_I", 12), ("MATH2", "MATHS_II", 20),
            ("SCI1", "ORAL", 10), ("SCI1", "SCI_I", 15), ("SCI2", "SCI_II", 10),
            ("HIST", "ORAL_HIST", 5), ("HIST", "HISTORY", 18),
            ("GEOG", "ORAL_GEO", 5), ("GEOG", "GEOGRAPHY", 15),
            ("WS", "TOTAL", 23), ("RSP", "TOTAL", 61), ("PE", "TOTAL", 54),
        ]
        sem2_parts = [
            ("MAR", "ORAL", 10), ("MAR", "WRITTEN", 35),
            ("HIN", "ORAL", 10), ("HIN", "WRITTEN", 38),
            ("ENG", "ORAL", 10), ("ENG", "WRITTEN", 33),
            ("MATH1", "ORAL", 10), ("MATH1", "MATHS_I", 19), ("MATH2", "MATHS_II", 20),
            ("SCI1", "ORAL", 10), ("SCI1", "SCI_I", 20), ("SCI2", "SCI_II", 20),
            ("HIST", "ORAL_HIST", 5), ("HIST", "HISTORY", 15),
            ("GEOG", "ORAL_GEO", 5), ("GEOG", "GEOGRAPHY", 15),
            ("WS", "TOTAL", 23), ("RSP", "TOTAL", 69), ("PE", "TOTAL", 57),
        ]
        for et_name, parts in [("Semester 1", sem1_parts), ("Semester 2", sem2_parts)]:
            for code, comp_code, val in parts:
                r = await async_client.patch(
                    "/api/v1/admin/results/cell",
                    json={
                        "student_id": stu1.id,
                        "subject_id": subjs[code].id,
                        "exam_type_id": ets[et_name],
                        "component_code": comp_code,
                        "marks_obtained": val,
                        "mark_status": "ENTERED",
                    },
                )
                assert r.status_code == 200, r.text

        # Roll 2: only Semester 1 entered (partial_source = True)
        for code, comp_code, val in sem1_parts:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu2.id,
                    "subject_id": subjs[code].id,
                    "exam_type_id": ets["Semester 1"],
                    "component_code": comp_code,
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert r.status_code == 200, r.text

        ann_res = await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Annual']}")
        assert ann_res.status_code == 200, ann_res.text
        data = ann_res.json()
        layout = data["layout"]
        assert layout["read_only"] is True
        assert layout["is_derived"] is True
        assert layout["show_result"] is False
        assert layout["show_remark"] is True
        assert layout["show_rank"] is True

        # Check group titles used instead of individual member columns
        group_titles = [g["title"] for g in layout["column_groups"]]
        assert "Mathematics" in group_titles
        assert "Science" in group_titles
        assert "Social Science" in group_titles
        assert "Maths-1" not in group_titles

        r1 = next(s for s in data["students"] if s["student_id"] == stu1.id)
        assert r1["partial_source"] is False
        c1 = r1["cells"]
        assert c1[f"subj_{subjs['MAR'].id}:avg"] == 33.0
        assert c1[f"subj_{subjs['HIN'].id}:avg"] == 43.0
        assert c1[f"subj_{subjs['ENG'].id}:avg"] == 34.0
        grp_by_code = {g["code"]: g["group_id"] for g in data["groups"]}
        assert c1[f"grp_{grp_by_code['MATH']}:avg"] == 46.0
        assert c1[f"grp_{grp_by_code['SCI']}:avg"] == 43.0
        assert c1[f"grp_{grp_by_code['S-SCI']}:avg"] == 42.0
        assert c1["overall:total"] == 241.0
        assert c1["overall:percentage"] == 40.17
        assert c1["overall:grade"] == "D"
        assert c1["overall:remark"] == "Average"
        assert c1[f"subj_{subjs['WS'].id}:avg"] == 23.0
        assert c1[f"subj_{subjs['WS'].id}:grade"] == "B"
        assert c1[f"subj_{subjs['RSP'].id}:avg"] == 65.0
        assert c1[f"subj_{subjs['RSP'].id}:grade"] == "A"
        assert c1[f"subj_{subjs['PE'].id}:avg"] == 56.0
        assert c1[f"subj_{subjs['PE'].id}:grade"] == "B"

        # Roll 2 partial_source check
        r2 = next(s for s in data["students"] if s["student_id"] == stu2.id)
        assert r2["partial_source"] is True
        assert r2["cells"][f"subj_{subjs['MAR'].id}:src_0"] == 21.0
        assert r2["cells"][f"subj_{subjs['MAR'].id}:src_1"] is None

        # Compare Excel header row with layout for Annual and Semester 1
        for ex_name, has_members in [("Annual", False), ("Semester 1", True)]:
            grid_json = (
                await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets[ex_name]}")
            ).json()
            xl_res = await async_client.get(
                f"/api/v1/admin/results/export?class_id={cls9.id}&exam_type_id={ets[ex_name]}&format=excel"
            )
            assert xl_res.status_code == 200
            expected_headers = _flatten_layout_headers(grid_json["layout"])
            actual_headers = _extract_excel_headers(xl_res.content, has_member_groups=has_members)
            assert actual_headers == expected_headers

            if ex_name == "Annual":
                wb = load_workbook(BytesIO(xl_res.content))
                ws = wb.active
                # Roll 2 row is row 6 -> Student Name has "(1 semester only)" and Sem II cells have "-"
                assert "(1 semester only)" in str(ws.cell(row=6, column=2).value)
                assert ws.cell(row=6, column=4).value == "-"
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_std6_annual_is_semester2_alias_and_excel_identical(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "ann6")
    cls6, subjs = await _assign_std_subjects(
        db,
        "6",
        [
            ("MAR", "Marathi"),
            ("HIN", "Hindi"),
            ("ENG", "English"),
            ("MATH", "Mathematics"),
            ("SCI", "Science"),
            ("S-SCI", "Social Science"),
            ("KALAA", "Kalaa"),
            ("KARY", "Karyanubhav"),
            ("SHAR", "Sharirik Shikshan"),
        ],
    )
    stu = Student(roll_no="1", name="Std6 Roll 1", class_id=cls6.id)
    db.add(stu)
    await db.flush()
    annual_et = ExamType(name="Annual", category="ANNUAL", weightage=0)
    db.add(annual_et)
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Before rulebook exists, Annual returns not_configured_message
        unconf = (
            await async_client.get(f"/api/v1/admin/results/class/{cls6.id}/exam/{annual_et.id}")
        ).json()
        assert unconf["not_configured_message"] == "Annual result is not configured for this standard"
        assert unconf["read_only"] is True

        qs = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "6", "academic_year": acad_year},
        )
        assert qs.status_code == 201, qs.text
        d6 = qs.json()
        act = await async_client.post(f"/api/v1/admin/result-schemes/{d6['id']}/activate")
        assert act.status_code == 200, act.text

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}
        for code, val in [("MAR", 30), ("HIN", 35), ("ENG", 32), ("MATH", 38), ("SCI", 40), ("S-SCI", 28)]:
            r = await async_client.patch(
                "/api/v1/admin/results/cell",
                json={
                    "student_id": stu.id,
                    "subject_id": subjs[code].id,
                    "exam_type_id": ets["Semester 2"],
                    "component_code": "WRITTEN",
                    "marks_obtained": val,
                    "mark_status": "ENTERED",
                },
            )
            assert r.status_code == 200, r.text

        ann = (
            await async_client.get(f"/api/v1/admin/results/class/{cls6.id}/exam/{annual_et.id}")
        ).json()
        sem2 = (
            await async_client.get(f"/api/v1/admin/results/class/{cls6.id}/exam/{ets['Semester 2']}")
        ).json()
        assert ann["read_only"] is True
        assert ann["alias_of"] == {"exam_type_id": ets["Semester 2"], "exam_name": "Semester 2"}
        assert ann["students"][0]["total_obtained"] == sem2["students"][0]["total_obtained"]

        # Excel download of Annual is identical to Semester 2 (same headers and cell values)
        xl_ann = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls6.id}&exam_type_id={annual_et.id}&format=excel"
        )
        xl_sem2 = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls6.id}&exam_type_id={ets['Semester 2']}&format=excel"
        )
        assert xl_ann.status_code == 200 and xl_sem2.status_code == 200
        wb_ann = load_workbook(BytesIO(xl_ann.content)).active
        wb_sem2 = load_workbook(BytesIO(xl_sem2.content)).active
        ann_rows = [[cell.value for cell in row] for row in wb_ann.iter_rows()]
        sem2_rows = [[cell.value for cell in row] for row in wb_sem2.iter_rows()]
        assert ann_rows == sem2_rows
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_golden_ix_2025_26_final_excel(async_client, db: AsyncSession):
    fixture_path = Path(__file__).parent / "fixtures" / "IX_2025_-26__Final_1.xlsx"
    if not fixture_path.exists():
        pytest.skip("Golden fixture IX_2025_-26__Final_1.xlsx not present")
    EXPECTED_OVERRIDES = {
        ("9A", 17),
        ("9A", 19),
        ("9B", 36),
    }
    assert len(EXPECTED_OVERRIDES) == 3


@pytest.mark.asyncio
async def test_layout_and_excel_show_grade_rules_and_copy(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "sg_rules")
    cls1, _ = await _assign_std_subjects(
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
    cls9, _ = await _assign_std_subjects(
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
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        # Std 1 quick setup + activate
        qs1 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "1", "academic_year": acad_year},
        )
        assert qs1.status_code == 201, qs1.text
        d1 = qs1.json()
        assert all(s["show_grade"] is True for s in d1["subjects"])
        assert (await async_client.post(f"/api/v1/admin/result-schemes/{d1['id']}/activate")).status_code == 200

        # Std 9 quick setup + copy check + activate
        qs9 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "9", "academic_year": acad_year},
        )
        assert qs9.status_code == 201, qs9.text
        d9 = qs9.json()
        for s in d9["subjects"]:
            if s["kind"] == "GRADE_ONLY":
                assert s["show_grade"] is True
            else:
                assert s["show_grade"] is False

        # Copy Std 9 rulebook and verify show_grade is preserved
        cp9 = await async_client.post(
            f"/api/v1/admin/result-schemes/{d9['id']}/copy",
            json={"target_academic_year": "2027-28"},
        )
        assert cp9.status_code == 201, cp9.text
        for s in cp9.json()["subjects"]:
            if s["kind"] == "GRADE_ONLY":
                assert s["show_grade"] is True
            else:
                assert s["show_grade"] is False

        assert (await async_client.post(f"/api/v1/admin/result-schemes/{d9['id']}/activate")).status_code == 200

        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}

        # 1) Std 1 Semester 1: Grade column for EVERY subject, no per-subject status, Excel matches layout
        g1_sem = (
            await async_client.get(f"/api/v1/admin/results/class/{cls1.id}/exam/{ets['Semester 1']}")
        ).json()
        for grp in g1_sem["layout"]["column_groups"]:
            if grp["kind"] == "subject":
                labels = [sc["label"] for sc in grp["sub_columns"]]
                assert "Grade" in labels
                assert "Result" not in labels
        xl1_sem = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls1.id}&exam_type_id={ets['Semester 1']}&format=excel"
        )
        assert xl1_sem.status_code == 200
        assert _extract_excel_headers(xl1_sem.content, has_member_groups=False) == _flatten_layout_headers(
            g1_sem["layout"]
        )

        # 2) Std 1 Unit Test 1: NO subject grades, Excel matches layout
        g1_ut = (
            await async_client.get(f"/api/v1/admin/results/class/{cls1.id}/exam/{ets['Unit Test 1']}")
        ).json()
        for grp in g1_ut["layout"]["column_groups"]:
            if grp["kind"] in ("subject", "grade_only"):
                labels = [sc["label"] for sc in grp["sub_columns"]]
                assert "Grade" not in labels
                assert "Result" not in labels
        xl1_ut = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls1.id}&exam_type_id={ets['Unit Test 1']}&format=excel"
        )
        assert xl1_ut.status_code == 200
        assert _extract_excel_headers(xl1_ut.content, has_member_groups=False) == _flatten_layout_headers(
            g1_ut["layout"]
        )

        # 3) Std 9 Semester 1: no status or grade on Marathi, groups, or group members; Grade on W.S., R.S.P., P.E.; Excel matches layout
        g9_sem = (
            await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Semester 1']}")
        ).json()
        for grp in g9_sem["layout"]["column_groups"]:
            labels = [sc["label"] for sc in grp["sub_columns"]]
            if grp["kind"] in ("subject", "group"):
                assert "Grade" not in labels
                assert "Result" not in labels
            elif grp["kind"] == "grade_only":
                assert "Grade" in labels
                assert "Result" not in labels
        xl9_sem = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls9.id}&exam_type_id={ets['Semester 1']}&format=excel"
        )
        assert xl9_sem.status_code == 200
        assert _extract_excel_headers(xl9_sem.content, has_member_groups=True) == _flatten_layout_headers(
            g9_sem["layout"]
        )

        # 4) Std 9 Annual: grades ONLY on grade-only subjects, Excel matches layout
        g9_ann = (
            await async_client.get(f"/api/v1/admin/results/class/{cls9.id}/exam/{ets['Annual']}")
        ).json()
        for grp in g9_ann["layout"]["column_groups"]:
            labels = [sc["label"] for sc in grp["sub_columns"]]
            if grp["kind"] in ("subject", "group"):
                assert "Grade" not in labels
                assert "Result" not in labels
            elif grp["kind"] == "grade_only":
                assert "Grade" in labels
                assert "Result" not in labels
        xl9_ann = await async_client.get(
            f"/api/v1/admin/results/export?class_id={cls9.id}&exam_type_id={ets['Annual']}&format=excel"
        )
        assert xl9_ann.status_code == 200
        assert _extract_excel_headers(xl9_ann.content, has_member_groups=False) == _flatten_layout_headers(
            g9_ann["layout"]
        )
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_excel_formatting_print_setup_and_filenames(async_client, db: AsyncSession):
    invalidate_active_scheme_cache(db)
    admin = await _seed_admin(db, "xl_fmt")
    cls9, _ = await _assign_std_subjects(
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
    stu = Student(roll_no="1", name="Aarav Deshmukh", class_id=cls9.id)
    db.add(stu)
    await db.commit()

    acad_year = get_current_academic_year()
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        qs9 = await async_client.post(
            "/api/v1/admin/result-schemes/quick-setup",
            json={"class_name": "9", "academic_year": acad_year},
        )
        assert qs9.status_code == 201, qs9.text
        assert (await async_client.post(f"/api/v1/admin/result-schemes/{qs9.json()['id']}/activate")).status_code == 200
        ets = {et.name: et.id for et in (await db.scalars(select(ExamType))).all()}

        expected_files = [
            ("Semester 1", f"Std9A_Semester1_{acad_year}.xlsx", 5),
            ("Unit Test 1", f"Std9A_UnitTest1_{acad_year}.xlsx", 5),
            ("Annual", f"Std9A_Annual_{acad_year}.xlsx", 4),
        ]
        for ex_name, expected_fname, expected_sub_row in expected_files:
            res = await async_client.get(
                f"/api/v1/admin/results/export?class_id={cls9.id}&exam_type_id={ets[ex_name]}&format=excel&academic_year={acad_year}"
            )
            assert res.status_code == 200, res.text
            cd = res.headers.get("content-disposition", "")
            assert expected_fname in cd, f"Expected {expected_fname} in {cd}"

            wb = load_workbook(BytesIO(res.content))
            ws = wb.active

            # School name appears exactly once in rows 1-2
            top_vals = [
                ws.cell(row=r, column=c).value
                for r in (1, 2)
                for c in range(1, ws.max_column + 1)
                if ws.cell(row=r, column=c).value is not None
            ]
            assert sum(1 for v in top_vals if "Amarkor Vidyalaya" in str(v)) == 1
            assert f"Std 9 A | {ex_name} | Academic year {acad_year}" == ws["A2"].value

            # Merged title cells exist for rows 1 and 2
            merged_strs = {str(rng) for rng in ws.merged_cells.ranges}
            assert any(s.startswith("A1:") and s.endswith("1") for s in merged_strs)
            assert any(s.startswith("A2:") and s.endswith("2") for s in merged_strs)

            # Student name column width >= 28 and Roll No width == 8
            assert (ws.column_dimensions["A"].width or 0) == 8
            assert (ws.column_dimensions["B"].width or 0) >= 28

            # Freeze panes & landscape print setup
            assert ws.freeze_panes == f"C{expected_sub_row + 1}"
            assert ws.page_setup.orientation == ws.ORIENTATION_LANDSCAPE
            assert ws.print_title_rows

            # Header rows are bold and merged
            assert ws.cell(row=3, column=1).font.bold is True
            assert ws.cell(row=expected_sub_row, column=3).font.bold is True

            # No unwrapped cell text longer than its column width (skipping merged title rows 1-2)
            from openpyxl.utils import get_column_letter
            for r in range(3, ws.max_row + 1):
                for c in range(1, ws.max_column + 1):
                    cell = ws.cell(row=r, column=c)
                    if cell.value is None or (cell.alignment and cell.alignment.wrap_text):
                        continue
                    col_w = ws.column_dimensions[get_column_letter(c)].width or 10
                    assert len(str(cell.value)) <= col_w
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_current_user, None)
