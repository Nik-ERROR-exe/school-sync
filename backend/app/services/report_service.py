import os
from io import BytesIO
from datetime import datetime
from typing import List
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from app.models.result import Result
from app.core.date_utils import get_current_academic_year

def generate_results_pdf(results: List[Result], school_name: str = "SchoolSync Academy") -> BytesIO:
    """
    Generates a high-quality, professional PDF report of approved student results
    using ReportLab.
    """
    buffer = BytesIO()
    
    # Page setup
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40
    )
    story = []
    
    styles = getSampleStyleSheet()
    
    # Premium Typography & Color styles matching modern designs
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=24,
        textColor=colors.HexColor('#1A365D'),  # Deep Navy Blue
        alignment=1,  # Center
        spaceAfter=8
    )
    
    subtitle_style = ParagraphStyle(
        'DocSubTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=12,
        textColor=colors.HexColor('#4A5568'),  # Dark Gray
        alignment=1,
        spaceAfter=24
    )
    
    cell_style = ParagraphStyle(
        'CellText',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        textColor=colors.HexColor('#2D3748')
    )
    
    cell_style_bold = ParagraphStyle(
        'CellTextBold',
        parent=cell_style,
        fontName='Helvetica-Bold'
    )
    
    # Document Header
    story.append(Paragraph(school_name, title_style))
    story.append(Paragraph("OFFICIAL STUDENT PERFORMANCE REPORT (APPROVED BATCH)", subtitle_style))
    story.append(Spacer(1, 10))
    
    # Table headers and contents
    data = [[
        Paragraph("<b>Roll No</b>", cell_style_bold),
        Paragraph("<b>Student Name</b>", cell_style_bold),
        Paragraph("<b>Class</b>", cell_style_bold),
        Paragraph("<b>Subject</b>", cell_style_bold),
        Paragraph("<b>Exam Type</b>", cell_style_bold),
        Paragraph("<b>Marks</b>", cell_style_bold),
        Paragraph("<b>Grade</b>", cell_style_bold)
    ]]
    
    for r in results:
        student_name = r.student.name if r.student else "N/A"
        roll_no = r.student.roll_no if r.student else "N/A"
        class_name = f"{r.student.school_class.class_name}{r.student.school_class.division}" if r.student and r.student.school_class else "N/A"
        subject_name = r.subject.subject_name if r.subject else "N/A"
        exam_name = r.exam_type.name if r.exam_type else "N/A"
        marks_str = f"{r.marks_obtained} / {r.total_marks} ({r.percentage}%)"
        grade_str = r.grade
        
        data.append([
            Paragraph(roll_no, cell_style),
            Paragraph(student_name, cell_style),
            Paragraph(class_name, cell_style),
            Paragraph(subject_name, cell_style),
            Paragraph(exam_name, cell_style),
            Paragraph(marks_str, cell_style),
            Paragraph(grade_str, cell_style)
        ])
        
    # Table layouts - margins: letter is 612 wide. 612 - 80 margins = 532 printable area
    t = Table(data, colWidths=[65, 120, 50, 105, 75, 82, 35])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#2B6CB0')),  # Soft Teal/Blue Header
        ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('BOTTOMPADDING', (0,0), (-1,0), 8),
        ('TOPPADDING', (0,0), (-1,0), 8),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#E2E8F0')),  # Subtle border lines
        # Alternating row background colors
        ('BACKGROUND', (0,1), (-1,-1), colors.HexColor('#F7FAFC')),
        ('BOTTOMPADDING', (0,1), (-1,-1), 6),
        ('TOPPADDING', (0,1), (-1,-1), 6),
    ]))
    
    story.append(t)
    doc.build(story)
    buffer.seek(0)
    return buffer

def _format_subtitle(class_display: str, exam_name: str, academic_year: str) -> str:
    parts = []
    if class_display:
        parts.append(class_display)
    if exam_name:
        parts.append(exam_name)
    if academic_year:
        parts.append(f"Academic year {academic_year}")
    return " | ".join(parts)


def _apply_sheet_print_setup(ws, row_sub: int) -> None:
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25
    ws.page_margins.top = 0.4
    ws.page_margins.bottom = 0.4
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2
    ws.print_title_rows = f"1:{row_sub}"


def _layout_col_width(sc: dict) -> float:
    key = sc.get("key") or ""
    if key == "overall:remark":
        return 14
    if key in ("overall:total", "overall:percentage", "overall:grade", "overall:result", "overall:rank"):
        return 11
    if key.endswith(":grade") or key.endswith(":avg"):
        return 10
    return 10


def _write_grouped_excel_sheet(
    ws,
    payload: dict,
    *,
    title_font: Font,
    subtitle_font: Font,
    group_font: Font,
    sub_font: Font,
    data_font: Font,
    bold_font: Font,
    group_fill: PatternFill,
    sub_fill: PatternFill,
    alt_fill: PatternFill,
    subtotal_fill: PatternFill,
    center: Alignment,
    left: Alignment,
    thin_border: Border,
) -> None:
    """Write Excel sheet with 3-row group headers, group summary cols, and trailing grade-only cols."""
    school_name = payload.get("school_name") or "School"
    class_display = payload.get("class_display") or ""
    exam_name = payload.get("exam_name") or ""
    subjects = payload.get("subjects") or []
    groups = payload.get("groups") or []
    students = payload.get("students") or []
    show_pass_fail = bool(payload.get("show_pass_fail", True))
    academic_year = payload.get("academic_year") or get_current_academic_year()

    group_by_id = {g.get("group_id"): g for g in groups if g.get("group_id") is not None}
    scored_subjects = [s for s in subjects if s.get("kind") != "GRADE_ONLY"]
    grade_only_subjects = [s for s in subjects if s.get("kind") == "GRADE_ONLY"]

    grp_summary_labels = ["Total", "Grade", "Result"] if show_pass_fail else ["Total"]
    overall_labels = ["Total", "%", "Grade", "Result"] if show_pass_fail else ["Total", "%", "Grade"]

    blocks: list[dict] = []
    seen_groups: set[int] = set()
    for subj in scored_subjects:
        gid = subj.get("group_id")
        if gid is not None and gid in group_by_id:
            if gid in seen_groups:
                continue
            seen_groups.add(gid)
            members = [m for m in scored_subjects if m.get("group_id") == gid]
            span = sum(len(m.get("components") or []) + 1 for m in members) + len(grp_summary_labels)
            blocks.append({"type": "group", "group": group_by_id[gid], "members": members, "span": span})
        else:
            span = len(subj.get("components") or []) + 1
            blocks.append({"type": "single", "subject": subj, "span": span})

    leading_cols = 2
    scored_cols = sum(b["span"] for b in blocks)
    overall_cols = len(overall_labels)
    grade_only_col_span = 2 if show_pass_fail else 1
    grade_only_cols = len(grade_only_subjects) * grade_only_col_span
    total_cols = leading_cols + scored_cols + overall_cols + grade_only_cols
    last_col_letter = get_column_letter(total_cols)

    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = school_name
    ws["A1"].font = title_font
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 28

    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = _format_subtitle(class_display, exam_name, academic_year)
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = center
    ws.row_dimensions[2].height = 20

    row_top, row_mid, row_sub = 3, 4, 5
    ws.cell(row=row_top, column=1, value="Roll No")
    ws.merge_cells(start_row=row_top, start_column=1, end_row=row_sub, end_column=1)
    ws.cell(row=row_top, column=2, value="Student Name")
    ws.merge_cells(start_row=row_top, start_column=2, end_row=row_sub, end_column=2)

    col = leading_cols + 1
    subtotal_col_indices: list[int] = []
    comp_col_widths: list[tuple[int, float]] = []

    for blk in blocks:
        if blk["type"] == "group":
            grp = blk["group"]
            span = blk["span"]
            ws.cell(row=row_top, column=col, value=grp.get("name_en") or grp.get("code") or "Group")
            if span > 1:
                ws.merge_cells(start_row=row_top, start_column=col, end_row=row_top, end_column=col + span - 1)
            mcol = col
            for m in blk["members"]:
                m_comps = m.get("components") or []
                m_span = len(m_comps) + 1
                ws.cell(row=row_mid, column=mcol, value=m.get("name") or "")
                if m_span > 1:
                    ws.merge_cells(start_row=row_mid, start_column=mcol, end_row=row_mid, end_column=mcol + m_span - 1)
                for c in m_comps:
                    lbl = c.get("label") or c.get("code") or ""
                    mx = c.get("max_marks")
                    ws.cell(row=row_sub, column=mcol, value=f"{lbl}\n/{mx:g}" if isinstance(mx, (int, float)) else lbl)
                    comp_col_widths.append((mcol, 10))
                    mcol += 1
                ws.cell(row=row_sub, column=mcol, value="एकूण")
                subtotal_col_indices.append(mcol)
                comp_col_widths.append((mcol, 10))
                mcol += 1
            ws.cell(row=row_mid, column=mcol, value="Group Total")
            if len(grp_summary_labels) > 1:
                ws.merge_cells(start_row=row_mid, start_column=mcol, end_row=row_mid, end_column=mcol + len(grp_summary_labels) - 1)
            for lbl in grp_summary_labels:
                ws.cell(row=row_sub, column=mcol, value=lbl)
                subtotal_col_indices.append(mcol)
                comp_col_widths.append((mcol, 10))
                mcol += 1
            col += span
        else:
            subj = blk["subject"]
            s_comps = subj.get("components") or []
            span = blk["span"]
            ws.cell(row=row_top, column=col, value=subj.get("name") or "")
            ws.merge_cells(start_row=row_top, start_column=col, end_row=row_mid, end_column=col + span - 1)
            scol = col
            for c in s_comps:
                lbl = c.get("label") or c.get("code") or ""
                mx = c.get("max_marks")
                ws.cell(row=row_sub, column=scol, value=f"{lbl}\n/{mx:g}" if isinstance(mx, (int, float)) else lbl)
                comp_col_widths.append((scol, 10))
                scol += 1
            ws.cell(row=row_sub, column=scol, value="एकूण")
            subtotal_col_indices.append(scol)
            comp_col_widths.append((scol, 10))
            col += span

    overall_start = col
    for idx_o, lbl in enumerate(overall_labels):
        ws.cell(row=row_top, column=overall_start + idx_o, value=lbl)
        ws.merge_cells(start_row=row_top, start_column=overall_start + idx_o, end_row=row_sub, end_column=overall_start + idx_o)
        comp_col_widths.append((overall_start + idx_o, 11))
    col += overall_cols

    for subj in grade_only_subjects:
        ws.cell(row=row_top, column=col, value=subj.get("name") or "")
        ws.merge_cells(
            start_row=row_top,
            start_column=col,
            end_row=row_mid,
            end_column=col + grade_only_col_span - 1,
        )
        ws.cell(row=row_sub, column=col, value="Mark")
        comp_col_widths.append((col, 10))
        if show_pass_fail:
            ws.cell(row=row_sub, column=col + 1, value="Grade")
            comp_col_widths.append((col + 1, 10))
        col += grade_only_col_span

    for r in (row_top, row_mid, row_sub):
        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = group_font if r in (row_top, row_mid) else sub_font
            cell.fill = group_fill if r == row_top else sub_fill
            cell.alignment = center
            cell.border = thin_border
    ws.row_dimensions[row_top].height = 24
    ws.row_dimensions[row_mid].height = 22
    ws.row_dimensions[row_sub].height = 34

    subtotal_set = set(subtotal_col_indices)
    for idx, stu in enumerate(students):
        r = row_sub + 1 + idx
        ws.cell(row=r, column=1, value=stu.get("roll_no") or "")
        ws.cell(row=r, column=2, value=stu.get("name") or "")
        subj_data_map = stu.get("subject_data") or {}
        grp_res_map = stu.get("group_results") or {}

        cpos = leading_cols + 1
        for blk in blocks:
            if blk["type"] == "group":
                gid = blk["group"].get("group_id")
                for m in blk["members"]:
                    sd = subj_data_map.get(m.get("id")) or {}
                    comp_marks = sd.get("components") or {}
                    for comp in m.get("components") or []:
                        val = comp_marks.get(comp.get("code")) if isinstance(comp_marks, dict) else None
                        ws.cell(row=r, column=cpos, value=val if val is not None else "")
                        cpos += 1
                    sub_v = sd.get("subtotal")
                    ws.cell(row=r, column=cpos, value=sub_v if sub_v is not None else "")
                    cpos += 1
                gr = grp_res_map.get(str(gid)) or {}
                ws.cell(row=r, column=cpos, value=gr.get("marks_obtained") if gr.get("marks_obtained") is not None else "")
                cpos += 1
                if show_pass_fail:
                    ws.cell(row=r, column=cpos, value=gr.get("grade") or "")
                    ws.cell(row=r, column=cpos + 1, value=gr.get("status") or "")
                    cpos += 2
            else:
                subj = blk["subject"]
                sd = subj_data_map.get(subj.get("id")) or {}
                comp_marks = sd.get("components") or {}
                for comp in subj.get("components") or []:
                    val = comp_marks.get(comp.get("code")) if isinstance(comp_marks, dict) else None
                    ws.cell(row=r, column=cpos, value=val if val is not None else "")
                    cpos += 1
                sub_v = sd.get("subtotal")
                ws.cell(row=r, column=cpos, value=sub_v if sub_v is not None else "")
                cpos += 1

        ws.cell(row=r, column=cpos, value=stu.get("grand_total") if stu.get("grand_total") is not None else "")
        ws.cell(row=r, column=cpos + 1, value=stu.get("percentage") if stu.get("percentage") is not None else "")
        ws.cell(row=r, column=cpos + 2, value=stu.get("grade") or "")
        cpos += 3
        if show_pass_fail:
            ws.cell(row=r, column=cpos, value=stu.get("result_status") or "")
            cpos += 1

        for subj in grade_only_subjects:
            sd = subj_data_map.get(subj.get("id")) or {}
            sub_v = sd.get("subtotal")
            ws.cell(row=r, column=cpos, value=sub_v if sub_v is not None else "")
            cpos += 1
            if show_pass_fail:
                ws.cell(row=r, column=cpos, value=sd.get("grade") or "")
                cpos += 1

        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = bold_font if c in subtotal_set else data_font
            cell.border = thin_border
            cell.alignment = left if c == 2 else center
            if c in subtotal_set:
                cell.fill = subtotal_fill
            elif idx % 2 == 1:
                cell.fill = alt_fill

    ws.column_dimensions[get_column_letter(1)].width = 8
    ws.column_dimensions[get_column_letter(2)].width = 30
    for col_idx, width in comp_col_widths:
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.freeze_panes = f"C{row_sub + 1}"
    _apply_sheet_print_setup(ws, row_sub)


def _write_layout_excel_sheet(
    ws,
    payload: dict,
    *,
    title_font: Font,
    subtitle_font: Font,
    group_font: Font,
    sub_font: Font,
    data_font: Font,
    bold_font: Font,
    group_fill: PatternFill,
    sub_fill: PatternFill,
    alt_fill: PatternFill,
    subtotal_fill: PatternFill,
    center: Alignment,
    left: Alignment,
    thin_border: Border,
) -> None:
    """Write Excel sheet directly from the canonical backend layout object."""
    school_name = payload.get("school_name") or "School"
    class_display = payload.get("class_display") or ""
    exam_name = payload.get("exam_name") or ""
    students = payload.get("students") or []
    layout = payload.get("layout") or {}
    col_groups = layout.get("column_groups") or []
    is_derived = bool(layout.get("is_derived", False))
    academic_year = payload.get("academic_year") or get_current_academic_year()

    has_member_groups = any(bool(g.get("members")) for g in col_groups)
    flat_sub_cols: list[dict] = [sc for g in col_groups for sc in (g.get("sub_columns") or [])]

    leading_cols = 2
    total_cols = leading_cols + len(flat_sub_cols)
    last_col_letter = get_column_letter(max(total_cols, 2))

    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = school_name
    ws["A1"].font = title_font
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 28

    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = _format_subtitle(class_display, exam_name, academic_year)
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = center
    ws.row_dimensions[2].height = 20

    row_top = 3
    row_mid = 4 if has_member_groups else 3
    row_sub = 5 if has_member_groups else 4

    ws.cell(row=row_top, column=1, value="Roll No")
    ws.merge_cells(start_row=row_top, start_column=1, end_row=row_sub, end_column=1)
    ws.cell(row=row_top, column=2, value="Student Name")
    ws.merge_cells(start_row=row_top, start_column=2, end_row=row_sub, end_column=2)

    col = leading_cols + 1
    summary_col_indices: set[int] = set()
    col_widths: list[tuple[int, float]] = []

    for g in col_groups:
        subs = g.get("sub_columns") or []
        span = len(subs)
        if span == 0:
            continue
        if not is_derived and g.get("kind") == "overall":
            for sc in subs:
                lbl = sc.get("label") or ""
                ws.cell(row=row_top, column=col, value=lbl)
                ws.merge_cells(start_row=row_top, start_column=col, end_row=row_sub, end_column=col)
                if sc.get("is_summary"):
                    summary_col_indices.add(col)
                col_widths.append((col, 11))
                col += 1
            continue

        ws.cell(row=row_top, column=col, value=g.get("title") or "")
        if has_member_groups and g.get("members"):
            if span > 1:
                ws.merge_cells(start_row=row_top, start_column=col, end_row=row_top, end_column=col + span - 1)
            mcol = col
            for m in g.get("members") or []:
                m_subs = m.get("sub_columns") or []
                if m_subs:
                    ws.cell(row=row_mid, column=mcol, value=m.get("title") or "")
                    if len(m_subs) > 1:
                        ws.merge_cells(start_row=row_mid, start_column=mcol, end_row=row_mid, end_column=mcol + len(m_subs) - 1)
                    mcol += len(m_subs)
            sum_subs = g.get("summary_columns") or []
            if sum_subs:
                ws.cell(row=row_mid, column=mcol, value="Group Total")
                if len(sum_subs) > 1:
                    ws.merge_cells(start_row=row_mid, start_column=mcol, end_row=row_mid, end_column=mcol + len(sum_subs) - 1)
        elif has_member_groups:
            ws.merge_cells(start_row=row_top, start_column=col, end_row=row_mid, end_column=col + span - 1)
        else:
            if span > 1:
                ws.merge_cells(start_row=row_top, start_column=col, end_row=row_top, end_column=col + span - 1)

        for sc in subs:
            lbl = sc.get("label") or ""
            mx = sc.get("max_marks")
            ws.cell(
                row=row_sub,
                column=col,
                value=f"{lbl}\n/{mx:g}" if isinstance(mx, (int, float)) else lbl,
            )
            if sc.get("is_summary"):
                summary_col_indices.add(col)
            col_widths.append((col, _layout_col_width(sc)))
            col += 1

    header_rows = (row_top, row_mid, row_sub) if has_member_groups else (row_top, row_sub)
    for r in header_rows:
        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = group_font if r in (row_top, row_mid) and r != row_sub else sub_font
            cell.fill = group_fill if r == row_top else sub_fill
            cell.alignment = center
            cell.border = thin_border
    ws.row_dimensions[row_top].height = 24
    if has_member_groups:
        ws.row_dimensions[row_mid].height = 22
    ws.row_dimensions[row_sub].height = 30

    fail_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    fail_font = Font(name="Calibri", size=11, bold=True, color="991B1B")

    for idx, stu in enumerate(students):
        r = row_sub + 1 + idx
        ws.row_dimensions[r].height = 20
        name_val = stu.get("name") or ""
        if stu.get("partial_source"):
            name_val = f"{name_val} (1 semester only)"
        ws.cell(row=r, column=1, value=stu.get("roll_no") or "")
        ws.cell(row=r, column=2, value=name_val)

        cells = stu.get("cells") or {}
        for c_offset, sc in enumerate(flat_sub_cols):
            c_idx = leading_cols + 1 + c_offset
            key = sc.get("key") or ""
            val = cells.get(key)
            cell = ws.cell(row=r, column=c_idx)
            if val is None or val == "":
                cell.value = "-"
            elif isinstance(val, (int, float)):
                cell.value = val
                if key == "overall:percentage":
                    cell.number_format = "0.00"
                elif float(val).is_integer():
                    cell.number_format = "0"
            else:
                cell.value = val

        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            is_grade_or_summary = c in summary_col_indices
            cell.font = bold_font if is_grade_or_summary else data_font
            cell.border = thin_border
            cell.alignment = left if c == 2 else center
            if is_grade_or_summary:
                cell.fill = subtotal_fill
            elif idx % 2 == 1:
                cell.fill = alt_fill

        for c_offset, sc in enumerate(flat_sub_cols):
            key = sc.get("key") or ""
            if key.endswith(":result"):
                res_cell = ws.cell(row=r, column=leading_cols + 1 + c_offset)
                if str(res_cell.value or "").upper() in ("FAIL", "INCOMPLETE"):
                    res_cell.fill = fail_fill
                    res_cell.font = fail_font

    ws.column_dimensions[get_column_letter(1)].width = 8
    ws.column_dimensions[get_column_letter(2)].width = 30
    for col_idx, width in col_widths:
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.freeze_panes = f"C{row_sub + 1}"
    _apply_sheet_print_setup(ws, row_sub)


def generate_results_excel(payload: dict) -> BytesIO:
    school_name = payload.get("school_name") or "School"
    class_display = payload.get("class_display") or ""
    exam_name = payload.get("exam_name") or ""
    subjects = payload.get("subjects") or []
    students = payload.get("students") or []

    academic_year = payload.get("academic_year") or get_current_academic_year()

    wb = Workbook()
    ws = wb.active
    ws.title = (exam_name or "Results")[:31]
    ws.views.sheetView[0].showGridLines = True

    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    subtitle_font = Font(name="Calibri", size=11, italic=True, color="475569")
    group_font = Font(name="Calibri", size=11, bold=True, color="0F172A")
    sub_font = Font(name="Calibri", size=11, bold=True, color="0F172A")
    data_font = Font(name="Calibri", size=11, color="0F172A")
    bold_font = Font(name="Calibri", size=11, bold=True, color="0F172A")

    group_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    alt_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    subtotal_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")

    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=False)
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    if payload.get("layout"):
        _write_layout_excel_sheet(
            ws,
            payload,
            title_font=title_font,
            subtitle_font=subtitle_font,
            group_font=group_font,
            sub_font=sub_font,
            data_font=data_font,
            bold_font=bold_font,
            group_fill=group_fill,
            sub_fill=sub_fill,
            alt_fill=alt_fill,
            subtotal_fill=subtotal_fill,
            center=center,
            left=left,
            thin_border=thin_border,
        )
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    has_groups_or_grade_only = bool(payload.get("groups")) or any(
        s.get("kind") == "GRADE_ONLY" for s in subjects
    )
    if has_groups_or_grade_only:
        _write_grouped_excel_sheet(
            ws,
            payload,
            title_font=title_font,
            subtitle_font=subtitle_font,
            group_font=group_font,
            sub_font=sub_font,
            data_font=data_font,
            bold_font=bold_font,
            group_fill=group_fill,
            sub_fill=sub_fill,
            alt_fill=alt_fill,
            subtotal_fill=subtotal_fill,
            center=center,
            left=left,
            thin_border=thin_border,
        )
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    leading_cols = 2
    show_pass_fail = bool(payload.get("show_pass_fail", True))
    trailing_labels = ["Total", "%", "Grade", "Result"] if show_pass_fail else ["Total", "%", "Grade"]
    trailing_cols = len(trailing_labels)
    subject_col_counts = [len(s.get("components") or []) + 1 for s in subjects]
    total_cols = leading_cols + sum(subject_col_counts) + trailing_cols
    last_col_letter = get_column_letter(total_cols)
    trailing_start = total_cols - trailing_cols + 1

    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = school_name
    ws["A1"].font = title_font
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 28

    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = _format_subtitle(class_display, exam_name, academic_year)
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = center
    ws.row_dimensions[2].height = 20

    row_group = 3
    row_sub = 4

    ws.cell(row=row_group, column=1, value="Roll No")
    ws.merge_cells(start_row=row_group, start_column=1, end_row=row_sub, end_column=1)
    ws.cell(row=row_group, column=2, value="Student Name")
    ws.merge_cells(start_row=row_group, start_column=2, end_row=row_sub, end_column=2)

    col = leading_cols + 1
    for subj in subjects:
        span = len(subj.get("components") or []) + 1
        ws.cell(row=row_group, column=col, value=subj.get("name") or "")
        if span > 1:
            ws.merge_cells(start_row=row_group, start_column=col, end_row=row_group, end_column=col + span - 1)
        col += span

    for i, label in enumerate(trailing_labels):
        ws.cell(row=row_group, column=trailing_start + i, value=label)
        ws.merge_cells(start_row=row_group, start_column=trailing_start + i, end_row=row_sub, end_column=trailing_start + i)

    col = leading_cols + 1
    for subj in subjects:
        for comp in (subj.get("components") or []):
            label = comp.get("label") or comp.get("code") or ""
            mx = comp.get("max_marks")
            text = f"{label}\n/{mx:g}" if isinstance(mx, (int, float)) else label
            ws.cell(row=row_sub, column=col, value=text)
            col += 1
        ws.cell(row=row_sub, column=col, value="एकूण")
        col += 1

    for r in (row_group, row_sub):
        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = group_font if r == row_group else sub_font
            cell.fill = group_fill if r == row_group else sub_fill
            cell.alignment = center
            cell.border = thin_border
    ws.row_dimensions[row_group].height = 24
    ws.row_dimensions[row_sub].height = 34

    for idx, stu in enumerate(students):
        r = row_sub + 1 + idx
        ws.cell(row=r, column=1, value=stu.get("roll_no") or "")
        ws.cell(row=r, column=2, value=stu.get("name") or "")

        col = leading_cols + 1
        subj_data_map = stu.get("subject_data") or {}
        for subj in subjects:
            sid = subj.get("id")
            sd = subj_data_map.get(sid) or {}
            comp_marks = sd.get("components") or {}
            for c in subj.get("components") or []:
                code = c.get("code")
                val = comp_marks.get(code) if isinstance(comp_marks, dict) else None
                ws.cell(row=r, column=col, value=val if val is not None else "")
                col += 1
            subtotal = sd.get("subtotal")
            ws.cell(row=r, column=col, value=subtotal if subtotal is not None else "")
            col += 1

        ws.cell(row=r, column=trailing_start + 0, value=stu.get("grand_total") if stu.get("grand_total") is not None else "")
        ws.cell(row=r, column=trailing_start + 1, value=stu.get("percentage") if stu.get("percentage") is not None else "")
        ws.cell(row=r, column=trailing_start + 2, value=stu.get("grade") or "")
        if show_pass_fail:
            ws.cell(row=r, column=trailing_start + 3, value=stu.get("result_status") or "")

        for c in range(1, total_cols + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = data_font
            cell.border = thin_border
            cell.alignment = left if c == 2 else center
            if idx % 2 == 1:
                cell.fill = alt_fill

        col = leading_cols + 1
        for subj in subjects:
            col += len(subj.get("components") or [])
            sub_cell = ws.cell(row=r, column=col)
            sub_cell.fill = subtotal_fill
            sub_cell.font = bold_font
            col += 1

    ws.column_dimensions[get_column_letter(1)].width = 8
    ws.column_dimensions[get_column_letter(2)].width = 30
    col = leading_cols + 1
    for subj in subjects:
        for _ in (subj.get("components") or []):
            ws.column_dimensions[get_column_letter(col)].width = 10
            col += 1
        ws.column_dimensions[get_column_letter(col)].width = 10
        col += 1
    ws.column_dimensions[get_column_letter(trailing_start)].width = 11
    ws.column_dimensions[get_column_letter(trailing_start + 1)].width = 11
    ws.column_dimensions[get_column_letter(trailing_start + 2)].width = 11
    if show_pass_fail:
        ws.column_dimensions[get_column_letter(trailing_start + 3)].width = 11

    ws.freeze_panes = f"C{row_sub + 1}"
    _apply_sheet_print_setup(ws, row_sub)

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer
