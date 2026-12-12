from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional
from app.database import get_db
from app.api.deps import get_current_user
from app.models.teacher import Teacher
from app.models.school_class import SchoolClass
from app.models.subject import Subject
from app.models.teacher_class import TeacherClass
from app.core.date_utils import get_current_academic_year
from app.models.teacher_class_subject import TeacherClassSubject
from app.services.result_engine.scheme_loader import load_active_scheme, subject_code_sort_key
from app.services.result_service import resolve_exam_components_batch

router = APIRouter(
    prefix="/teacher/subjects",
    tags=["Teacher - Subjects"],
)

@router.get("/")
@router.get("")
async def list_all_subjects(
    current_user: Teacher = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns all subjects (read-only list).
    Teachers need this to look up subject names for their timetable grid display.
    """
    stmt = select(Subject).order_by(Subject.id)
    result = await db.execute(stmt)
    subjects = result.scalars().all()
    return [
        {"id": s.id, "subject_name": s.subject_name, "code": s.code}
        for s in subjects
    ]


@router.get("/by-class/{class_id}")
async def get_teacher_subjects_by_class(
    class_id: int,
    exam_type_id: Optional[int] = Query(None),
    current_user: Teacher = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns subjects taught by the current teacher in a specific class.
    If exam_type_id is provided, includes configured max_marks and needs_config status.
    Raises 403 Forbidden if teacher is not assigned to the class in TeacherClass.
    """
    # 1. Verify teacher assignment to this class
    is_assigned_class = (await db.execute(
        select(TeacherClass.id).where(
            TeacherClass.teacher_id == current_user.id,
            TeacherClass.class_id == class_id
        ).limit(1)
    )).scalar_one_or_none()

    if not is_assigned_class:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned to this class."
        )

    # 2. Get subjects taught by teacher in this class
    subject_ids = (await db.scalars(
        select(TeacherClassSubject.subject_id).where(
            TeacherClassSubject.teacher_id == current_user.id,
            TeacherClassSubject.class_id == class_id
        )
    )).all()

    if not subject_ids:
        return []

    subjects = list((await db.scalars(
        select(Subject)
        .where(Subject.id.in_(subject_ids))
    )).all())

    # 3. Order subjects by active rulebook display_order (falling back to main-first)
    #    and resolve configured components if exam_type_id is provided.
    comps_by_subject: dict[int, list] = {}
    school_class = await db.get(SchoolClass, class_id)
    scheme_order_map: dict[int, int] = {}
    exam_is_configured = False
    if school_class:
        academic_year = get_current_academic_year()
        active_scheme = await load_active_scheme(db, school_class.class_name, academic_year)
        if active_scheme is not None:
            scheme_order_map = {
                ss.subject_id: idx for idx, ss in enumerate(active_scheme.subjects)
            }
            if exam_type_id:
                ex_cfg = next(
                    (e for e in active_scheme.exams if e.exam_type_id == exam_type_id),
                    None,
                )
                exam_is_configured = bool(
                    ex_cfg is not None and any(ex_cfg.components_by_subject.values())
                )
        if exam_type_id:
            by_key, _ = await resolve_exam_components_batch(
                db,
                [school_class.class_name],
                academic_year,
                subject_ids,
                [exam_type_id],
            )
            for sid in subject_ids:
                resolved = by_key.get((school_class.class_name, sid, exam_type_id), [])
                if resolved:
                    comps_by_subject[sid] = resolved

    subjects.sort(
        key=lambda s: (
            0 if s.id in scheme_order_map else 1,
            scheme_order_map.get(s.id, 0),
            subject_code_sort_key(s.code, s.id),
        )
    )

    if exam_is_configured:
        subjects = [s for s in subjects if s.id in comps_by_subject]

    response = []
    for s in subjects:
        comps = comps_by_subject.get(s.id, []) if exam_type_id is not None else []
        response.append({
            "id": s.id,
            "subject_name": s.subject_name,
            "code": s.code,
            "max_marks": float(sum(c.max_marks for c in comps)) if exam_type_id is not None else None,
            "needs_config": (not comps) if exam_type_id is not None else False,
            "components": [
                {
                    "component_code": c.component_code,
                    "display_label": c.display_label,
                    "max_marks": float(c.max_marks),
                    "display_order": c.display_order,
                }
                for c in comps
            ],
        })

    return response
