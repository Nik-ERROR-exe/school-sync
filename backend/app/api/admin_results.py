import asyncio
import csv
import io
import re
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional
from app.database import get_db
from app.api.deps import require_module
from app.core.exceptions import ForbiddenException
from app.core.modules import ModuleKey
from app.models.teacher import Teacher
from app.models.result import Result
from app.models.student import Student
from app.models.exam_type import ExamType
from app.schemas.result import ResultResponse, ResultUpdate, ResultBatchCreateWithComponents
from app.schemas.result_component import ResultCellPatchRequest, ResultCellSubjectResponse
from app.core.date_utils import get_current_academic_year
from app.services.result_service import (
    build_class_results_layout,
    compute_class_exam_results,
    create_result_batch_with_components,
    patch_result_cell,
    update_result_with_components,
)
from app.services.report_service import generate_results_excel

router = APIRouter(
    prefix="/admin/results",
    tags=["Admin - Student Results"],
    dependencies=[Depends(require_module(ModuleKey.RESULTS_REVIEW))]
)


@router.get("/", response_model=List[ResultResponse])
async def list_results(
    status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    """Flat list of all results, filterable by status asynchronously."""
    stmt = (
        select(Result)
        .options(
            joinedload(Result.student).joinedload(Student.school_class),
            joinedload(Result.subject),
            joinedload(Result.exam_type),
        )
    )
    if status:
        stmt = stmt.where(Result.status == status)

    res = await db.execute(stmt)
    results = res.scalars().unique().all()
    return [
        ResultResponse(
            id=r.id,
            student_id=r.student_id,
            student_roll_no=r.student.roll_no if r.student else None,
            student_name=r.student.name if r.student else None,
            student_class=r.student.school_class.class_name if r.student and r.student.school_class else None,
            student_division=r.student.school_class.division if r.student and r.student.school_class else None,
            subject_id=r.subject_id,
            subject_name=r.subject.subject_name if r.subject else None,
            subject_code=r.subject.code if r.subject else None,
            exam_type_id=r.exam_type_id,
            exam_type_name=r.exam_type.name if r.exam_type else None,
            marks_obtained=r.marks_obtained,
            total_marks=r.total_marks,
            percentage=r.percentage,
            grade=r.grade,
            status=r.status,
            submitted_by_id=r.submitted_by_id,
            approved_by_id=r.approved_by_id,
        )
        for r in results
    ]


@router.post("/", response_model=List[ResultResponse], status_code=201)
async def create_or_update_results(
    req: ResultBatchCreateWithComponents,
    current_user: Teacher = Depends(require_module(ModuleKey.RESULTS_REVIEW)),
    db: AsyncSession = Depends(get_db)
):
    """Create or update results directly as an admin or delegated reviewer asynchronously."""
    if current_user.role != "ADMIN" and req.results:
        req_keys = {(d.student_id, d.subject_id, d.exam_type_id) for d in req.results}
        existing_rows = (
            await db.execute(
                select(Result.student_id, Result.subject_id, Result.exam_type_id, Result.submitted_by_id).where(
                    Result.student_id.in_({k[0] for k in req_keys}),
                    Result.subject_id.in_({k[1] for k in req_keys}),
                    Result.exam_type_id.in_({k[2] for k in req_keys}),
                )
            )
        ).all()
        for s_id, subj_id, ex_id, sub_by in existing_rows:
            if (s_id, subj_id, ex_id) in req_keys and sub_by == current_user.id:
                raise ForbiddenException("Cannot override or approve your own submitted result")

    results = await create_result_batch_with_components(db, req.results, current_user.id, is_admin=True)
    return [
        ResultResponse(
            id=r.id,
            student_id=r.student_id,
            student_roll_no=r.student.roll_no if r.student else None,
            student_name=r.student.name if r.student else None,
            student_class=r.student.school_class.class_name if r.student and r.student.school_class else None,
            student_division=r.student.school_class.division if r.student and r.student.school_class else None,
            subject_id=r.subject_id,
            subject_name=r.subject.subject_name if r.subject else None,
            subject_code=r.subject.code if r.subject else None,
            exam_type_id=r.exam_type_id,
            exam_type_name=r.exam_type.name if r.exam_type else None,
            marks_obtained=r.marks_obtained,
            total_marks=r.total_marks,
            percentage=r.percentage,
            grade=r.grade,
            status=r.status,
            submitted_by_id=r.submitted_by_id,
            approved_by_id=r.approved_by_id,
        )
        for r in results
    ]


@router.get("/class/{class_id}/exam/{exam_type_id}")
async def get_results_by_class_and_exam(
    class_id: int,
    exam_type_id: int,
    academic_year: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    """Returns results grouped by student for a given class and exam type asynchronously."""
    comp = await compute_class_exam_results(db, class_id, exam_type_id, academic_year=academic_year)
    if comp.school_class is None:
        return {"students": [], "subjects": [], "groups": [], "show_pass_fail": True}

    subject_list = []
    for s in comp.subjects:
        cfg = comp.subject_configs[s.id]
        subject_list.append({
            "id": s.id,
            "name": s.subject_name,
            "kind": cfg.kind,
            "show_grade": cfg.show_grade,
            "group_id": cfg.group_id,
            "components": [
                {
                    "component_code": c.component_code,
                    "display_label": c.display_label,
                    "max_marks": float(c.max_marks),
                    "display_order": c.display_order,
                }
                for c in cfg.components
            ],
        })

    groups_list = [
        {
            "group_id": g.group_id,
            "code": g.code,
            "name_en": g.name_en,
            "name_mr": g.name_mr,
            "counts_in_total": g.counts_in_total,
            "counts_in_pass": g.counts_in_pass,
            "pass_marks": float(g.pass_marks) if g.pass_marks is not None else None,
            "member_subject_ids": list(g.member_subject_ids),
        }
        for g in comp.groups
    ]

    layout, cells_by_student = build_class_results_layout(comp)
    students_list = []
    for student in comp.students:
        student_subjects = []
        for subj in comp.subjects:
            r = comp.results_lookup.get((student.id, subj.id))
            sr = comp.subject_results[(student.id, subj.id)]
            comps = comp.components_lookup.get(r.id, {}) if r else {}
            statuses = comp.component_statuses_lookup.get(r.id, {}) if r else {}
            all_codes = list(dict.fromkeys([*comps.keys(), *statuses.keys()]))
            student_subjects.append({
                "subject_id": subj.id,
                "subject_name": subj.subject_name,
                "components": [
                    {
                        "component_code": code,
                        "marks_obtained": float(comps[code]) if code in comps else None,
                        "mark_status": statuses.get(code, "ENTERED"),
                    }
                    for code in all_codes
                ],
                "marks_obtained": float(sr.marks_obtained) if sr.marks_obtained is not None else None,
                "total_marks": float(sr.total_marks) if sr.total_marks is not None else None,
                "percentage": float(sr.percentage) if sr.percentage is not None else None,
                "grade": sr.grade,
                "status": sr.status,
                "result_id": r.id if r else None,
            })

        ov = comp.overall_results[student.id]
        group_results_map = {}
        for g in comp.groups:
            grp_sr = comp.group_results.get((student.id, g.group_id))
            if grp_sr is not None:
                group_results_map[str(g.group_id)] = {
                    "group_id": g.group_id,
                    "code": g.code,
                    "name_en": g.name_en,
                    "name_mr": g.name_mr,
                    "marks_obtained": float(grp_sr.marks_obtained) if grp_sr.marks_obtained is not None else None,
                    "total_marks": float(grp_sr.total_marks),
                    "percentage": float(grp_sr.percentage) if grp_sr.percentage is not None else None,
                    "grade": grp_sr.grade,
                    "status": grp_sr.status,
                }
        students_list.append({
            "student_id": student.id,
            "roll_no": student.roll_no or "",
            "name": student.name,
            "total_obtained": float(ov.total_obtained) if ov.total_obtained is not None else None,
            "total_max": float(ov.total_max),
            "percentage": float(ov.percentage) if ov.percentage is not None else None,
            "grade": ov.grade,
            "remark": ov.remark,
            "result_status": ov.result_status,
            "rank": comp.ranks.get(student.id),
            "partial_source": student.id in comp.partial_source_students,
            "cells": cells_by_student.get(student.id, {}),
            "subjects": student_subjects,
            "group_results": group_results_map,
        })

    return {
        "students": students_list,
        "subjects": subject_list,
        "groups": groups_list,
        "show_pass_fail": comp.show_pass_fail,
        "read_only": layout["read_only"],
        "alias_of": layout["alias_of"],
        "not_configured_message": layout["not_configured_message"],
        "layout": layout,
    }


@router.patch("/cell", response_model=ResultCellSubjectResponse)
async def patch_single_result_cell(
    req: ResultCellPatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: Teacher = Depends(require_module(ModuleKey.RESULTS_REVIEW)),
):
    """Upsert or clear a single component cell and recompute that subject row."""
    if current_user.role != "ADMIN":
        existing_sub_by = (
            await db.execute(
                select(Result.submitted_by_id)
                .where(
                    Result.student_id == req.student_id,
                    Result.subject_id == req.subject_id,
                    Result.exam_type_id == req.exam_type_id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing_sub_by == current_user.id:
            raise ForbiddenException("Cannot override or approve your own submitted result")
    return await patch_result_cell(db, req, current_user.id, is_admin=True)


@router.put("/{result_id}", response_model=ResultResponse)
async def update_result(
    result_id: int,
    data: ResultUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: Teacher = Depends(require_module(ModuleKey.RESULTS_REVIEW)),
):
    """Update marks for a single result record (admin override) asynchronously."""
    if current_user.role != "ADMIN":
        existing_sub_by = (
            await db.execute(
                select(Result.submitted_by_id).where(Result.id == result_id)
            )
        ).scalar_one_or_none()
        if existing_sub_by == current_user.id:
            raise ForbiddenException("Cannot override or approve your own submitted result")

    update_data = data.model_dump(exclude_unset=True)

    try:
        result = await update_result_with_components(db, result_id, update_data)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ResultResponse(
        id=result.id,
        student_id=result.student_id,
        student_roll_no=result.student.roll_no if result.student else None,
        student_name=result.student.name if result.student else None,
        student_class=result.student.school_class.class_name if result.student and result.student.school_class else None,
        student_division=result.student.school_class.division if result.student and result.student.school_class else None,
        subject_id=result.subject_id,
        subject_name=result.subject.subject_name if result.subject else None,
        subject_code=result.subject.code if result.subject else None,
        exam_type_id=result.exam_type_id,
        exam_type_name=result.exam_type.name if result.exam_type else None,
        marks_obtained=result.marks_obtained,
        total_marks=result.total_marks,
        percentage=result.percentage,
        grade=result.grade,
        status=result.status,
        submitted_by_id=result.submitted_by_id,
        approved_by_id=result.approved_by_id,
    )


@router.get("/export")
async def export_results(
    class_id: int = Query(...),
    exam_type_id: int = Query(...),
    format: str = Query("csv"),
    academic_year: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    exam_type = (await db.execute(
        select(ExamType).where(ExamType.id == exam_type_id)
    )).scalars().first()
    if exam_type is None:
        raise HTTPException(status_code=404, detail="Exam type not found")

    comp = await compute_class_exam_results(db, class_id, exam_type_id, academic_year=academic_year)
    if comp.school_class is None:
        raise HTTPException(status_code=404, detail="Class not found")
    if comp.not_configured_message:
        raise HTTPException(status_code=400, detail=comp.not_configured_message)

    layout, cells_by_student = build_class_results_layout(comp)
    effective_exam_name = comp.alias_of["exam_name"] if comp.alias_of else exam_type.name

    payload_subjects = []
    for s in comp.subjects:
        cfg = comp.subject_configs[s.id]
        payload_subjects.append({
            "id": s.id,
            "name": s.subject_name,
            "kind": cfg.kind,
            "group_id": cfg.group_id,
            "components": [
                {
                    "code": c.component_code,
                    "label": c.display_label,
                    "max_marks": float(c.max_marks),
                    "display_order": c.display_order,
                }
                for c in cfg.components
            ],
        })

    payload_groups = [
        {
            "group_id": g.group_id,
            "code": g.code,
            "name_en": g.name_en,
            "name_mr": g.name_mr,
            "member_subject_ids": list(g.member_subject_ids),
        }
        for g in comp.groups
    ]

    payload_students = []
    for student in comp.students:
        subject_data = {}
        for subj in comp.subjects:
            r = comp.results_lookup.get((student.id, subj.id))
            sr = comp.subject_results[(student.id, subj.id)]
            comps = comp.components_lookup.get(r.id, {}) if r else {}
            subject_data[subj.id] = {
                "components": {k: float(v) for k, v in comps.items()},
                "subtotal": float(sr.marks_obtained) if sr.marks_obtained is not None else None,
                "total_max": float(sr.total_marks),
                "grade": sr.grade,
                "status": sr.status,
            }

        ov = comp.overall_results[student.id]
        has_any = ov.total_obtained is not None
        group_results_map = {}
        for g in comp.groups:
            grp_sr = comp.group_results.get((student.id, g.group_id))
            if grp_sr is not None:
                group_results_map[str(g.group_id)] = {
                    "marks_obtained": float(grp_sr.marks_obtained) if grp_sr.marks_obtained is not None else None,
                    "total_marks": float(grp_sr.total_marks),
                    "grade": grp_sr.grade,
                    "status": grp_sr.status,
                }
        payload_students.append({
            "roll_no": student.roll_no or "",
            "name": student.name,
            "partial_source": student.id in comp.partial_source_students,
            "cells": cells_by_student.get(student.id, {}),
            "subject_data": subject_data,
            "group_results": group_results_map,
            "grand_total": float(ov.total_obtained) if has_any and ov.total_obtained is not None else None,
            "grand_max": float(ov.total_max) if has_any else None,
            "percentage": float(ov.percentage) if has_any and ov.percentage is not None else None,
            "grade": ov.grade or "",
            "remark": ov.remark or "",
            "result_status": ov.result_status,
            "rank": comp.ranks.get(student.id),
        })

    effective_year = academic_year or get_current_academic_year()
    std_clean = re.sub(r"[^A-Za-z0-9]", "", str(comp.school_class.class_name or ""))
    div_raw = str(comp.school_class.division or "").strip()
    div_clean = re.sub(r"[^A-Za-z0-9]", "", div_raw)
    std_part = f"Std{std_clean}{div_clean}" if div_clean else f"Std{std_clean}_All"
    exam_clean = re.sub(r"[^A-Za-z0-9]", "", str(effective_exam_name or "")) or "Results"
    year_clean = re.sub(r"[^A-Za-z0-9-]", "", str(effective_year or ""))
    export_stem = f"{std_part}_{exam_clean}_{year_clean}" if year_clean else f"{std_part}_{exam_clean}"

    class_subtitle = (
        f"Std {comp.school_class.class_name} {comp.school_class.division}".strip()
        if div_raw
        else f"Std {comp.school_class.class_name}".strip()
    )

    payload = {
        "school_name": "Amarkor Vidyalaya",
        "class_display": class_subtitle,
        "exam_name": effective_exam_name,
        "academic_year": effective_year,
        "show_pass_fail": comp.show_pass_fail,
        "layout": layout,
        "subjects": payload_subjects,
        "groups": payload_groups,
        "students": payload_students,
    }

    if format == "excel":
        buffer = await asyncio.to_thread(generate_results_excel, payload)
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{export_stem}.xlsx"'}
        )

    # 6) Component-aware CSV export
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Roll No", "Student Name", "Subject", "Component", "Marks", "Max"])
    for stu in payload_students:
        for s in payload_subjects:
            sd = stu["subject_data"].get(s["id"]) or {}
            marks_map = sd.get("components") or {}
            for comp in s.get("components") or []:
                writer.writerow([
                    stu["roll_no"],
                    stu["name"],
                    s["name"],
                    comp["label"],
                    marks_map.get(comp["code"], ""),
                    comp["max_marks"],
                ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=results_class{class_id}_exam_{exam_type_id}.csv"},
    )