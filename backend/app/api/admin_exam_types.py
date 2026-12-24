from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List
from app.database import get_db
from app.api.deps import require_any_module, require_module
from app.core.modules import ModuleKey
from app.models.exam_type import ExamType
from app.schemas.exam_type import ExamTypeCreate, ExamTypeUpdate, ExamTypeResponse
from app.core.exceptions import ResourceNotFoundException, ConflictException
from app.services.result_engine.scheme_loader import is_unit_exam_type

router = APIRouter(
    prefix="/admin/exam-types",
    tags=["Admin - Exam Types"],
)


@router.post(
    "/",
    response_model=ExamTypeResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_module(ModuleKey.RULEBOOKS))],
)
async def create_exam_type(data: ExamTypeCreate, db: AsyncSession = Depends(get_db)):
    """Creates a new exam type (e.g. Midterm, Quiz, Final) with weightage asynchronously."""
    resolved_category = data.category
    if not resolved_category:
        norm = " ".join((data.name or "").strip().lower().split())
        if not is_unit_exam_type(data.name, None) and (
            norm in {"annual", "final", "term 1", "term 2"} or "semester" in norm or norm.startswith("sem ")
        ):
            resolved_category = "SEMESTER"
        else:
            resolved_category = "UNIT"
    db_exam = ExamType(name=data.name, weightage=data.weightage, category=resolved_category)
    db.add(db_exam)
    await db.commit()
    await db.refresh(db_exam)
    return db_exam


@router.get(
    "/",
    response_model=List[ExamTypeResponse],
    dependencies=[Depends(require_any_module(ModuleKey.RULEBOOKS, ModuleKey.RESULTS_REVIEW))],
)
async def list_exam_types(db: AsyncSession = Depends(get_db)):
    """Lists all available exam types asynchronously."""
    stmt = select(ExamType).order_by(ExamType.id)
    res = await db.execute(stmt)
    return list(res.scalars().all())


@router.delete(
    "/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_module(ModuleKey.RULEBOOKS))],
)
async def delete_exam_type(id: int, db: AsyncSession = Depends(get_db)):
    """Deletes an exam type asynchronously."""
    exam = await db.get(ExamType, id)
    if not exam:
        raise ResourceNotFoundException("ExamType", str(id))
    await db.delete(exam)
    await db.commit()
    return None
