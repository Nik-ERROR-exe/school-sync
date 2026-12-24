from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
from app.database import get_db
from app.api.deps import get_current_user
from app.models.teacher import Teacher
from app.models.teacher_class_subject import TeacherClassSubject
from app.schemas.result import ResultResponse, ResultSubmitRequest, ResultBatchCreateWithComponents
from app.schemas.result_component import ResultCellPatchRequest, ResultCellSubjectResponse
from app.services.result_service import (
    build_class_results_layout,
    compute_class_exam_results,
    create_result_batch_with_components,
    patch_result_cell,
)

router = APIRouter(prefix="/teacher/results", tags=["Teacher - Results"])

# LEGACY — retired in Stage 1b-4. Use POST /teacher/results/ instead.
@router.post("/submit", status_code=status.HTTP_200_OK)
async def submit_results(
    req: ResultSubmitRequest,
    current_user: Teacher = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Retired: single-subject results submission.
    """
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="This endpoint has been retired; use POST /teacher/results/ instead.",
    )

@router.post("/", response_model=List[ResultResponse], status_code=status.HTTP_201_CREATED)
async def submit_student_results(
    req: ResultBatchCreateWithComponents,
    current_user: Teacher = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Submits or updates a batch of student exam marks. Results are initialized with 'submitted' status.
    """
    results = await create_result_batch_with_components(db, req.results, current_user.id)

    # Map raw models to response list
    response_data = []
    for r in results:
        response_data.append(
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
                approved_by_id=r.approved_by_id
            )
        )
    return response_data


@router.patch("/cell", response_model=ResultCellSubjectResponse)
async def patch_single_result_cell(
    req: ResultCellPatchRequest,
    current_user: Teacher = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upsert or clear a single component cell for a class/subject the teacher teaches."""
    return await patch_result_cell(db, req, current_user.id, is_admin=False)


@router.get("/class/{class_id}/exam/{exam_type_id}")
async def get_results_by_class_and_exam(
    class_id: int,
    exam_type_id: int,
    current_user: Teacher = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns results grouped by student for a given class and exam type.
    Only includes subjects the teacher teaches in this class.
    Format: { students: [...], subjects: [...] }
    Includes student overall total marks, percentage, grade, and rank.
    """
    # 1. Verify teacher teaches in this class
    teaches_here = (await db.execute(
        select(TeacherClassSubject.id).where(
            TeacherClassSubject.teacher_id == current_user.id,
            TeacherClassSubject.class_id == class_id
        ).limit(1)
    )).scalar_one_or_none()

    if not teaches_here:
        raise HTTPException(status_code=403, detail="You are not assigned to this class.")

    # 2. Fetch subject IDs this teacher teaches in this class
    teacher_subject_ids = set(
        (
            await db.execute(
                select(TeacherClassSubject.subject_id)
                .where(
                    TeacherClassSubject.teacher_id == current_user.id,
                    TeacherClassSubject.class_id == class_id,
                )
                .distinct()
            )
        )
        .scalars()
        .all()
    )

    if not teacher_subject_ids:
        return {"students": [], "subjects": [], "show_pass_fail": True}

    comp = await compute_class_exam_results(db, class_id, exam_type_id)
    if comp.school_class is None:
        return {"students": [], "subjects": [], "show_pass_fail": True}

    teacher_subjects = [s for s in comp.subjects if s.id in teacher_subject_ids]

    subject_list = []
    for s in teacher_subjects:
        cfg = comp.subject_configs[s.id]
        subject_list.append({
            "id": s.id,
            "name": s.subject_name,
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

    layout, cells_by_student = build_class_results_layout(comp, subject_ids_filter=teacher_subject_ids)
    students_list = []
    for student in comp.students:
        student_subjects = []
        for subj in teacher_subjects:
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
        })

    return {
        "students": students_list,
        "subjects": subject_list,
        "show_pass_fail": comp.show_pass_fail,
        "read_only": layout["read_only"],
        "alias_of": layout["alias_of"],
        "not_configured_message": layout["not_configured_message"],
        "layout": layout,
    }