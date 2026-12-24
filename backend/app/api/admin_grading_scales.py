from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_module
from app.core.modules import ModuleKey
from app.database import get_db
from app.models.result_scheme import GradeBand, GradingScale, ResultScheme, SchemeSubject
from app.services.result_engine.scheme_loader import invalidate_active_scheme_cache
from app.schemas.grading_scale import (
    GradingScaleCreate,
    GradingScaleResponse,
    GradingScaleUpdate,
)

router = APIRouter(
    prefix="/admin/grading-scales",
    tags=["Admin - Grading Scales"],
    dependencies=[Depends(require_module(ModuleKey.RULEBOOKS))],
)


async def _load_scale(db: AsyncSession, scale_id: int) -> GradingScale:
    stmt = (
        select(GradingScale)
        .options(selectinload(GradingScale.bands))
        .where(GradingScale.id == scale_id)
        .execution_options(populate_existing=True)
    )
    scale = (await db.scalars(stmt)).first()
    if scale is None:
        raise HTTPException(status_code=404, detail="Grading scale not found")
    return scale


@router.get("/", response_model=List[GradingScaleResponse])
async def list_grading_scales(db: AsyncSession = Depends(get_db)):
    stmt = select(GradingScale).options(selectinload(GradingScale.bands)).order_by(GradingScale.id)
    return list((await db.scalars(stmt)).unique().all())


@router.get("/{scale_id}", response_model=GradingScaleResponse)
async def get_grading_scale(scale_id: int, db: AsyncSession = Depends(get_db)):
    return await _load_scale(db, scale_id)


@router.post("/", response_model=GradingScaleResponse, status_code=status.HTTP_201_CREATED)
async def create_grading_scale(data: GradingScaleCreate, db: AsyncSession = Depends(get_db)):
    clean_name = data.name.strip()
    existing = (
        await db.scalars(
            select(GradingScale).where(func.lower(GradingScale.name) == clean_name.lower())
        )
    ).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"A grading scale named '{existing.name}' already exists.",
        )

    scale = GradingScale(name=clean_name, basis=data.basis)
    db.add(scale)
    await db.flush()

    for b in data.bands:
        db.add(
            GradeBand(
                scale_id=scale.id,
                grade=b.grade,
                min_value=b.min_value,
                remark=b.remark,
                grade_point=b.grade_point,
                is_fail=b.is_fail,
                sort_order=b.sort_order,
            )
        )
    await db.commit()
    invalidate_active_scheme_cache(db)
    return await _load_scale(db, scale.id)


@router.put("/{scale_id}", response_model=GradingScaleResponse)
async def update_grading_scale(
    scale_id: int, data: GradingScaleUpdate, db: AsyncSession = Depends(get_db)
):
    scale = await _load_scale(db, scale_id)
    if data.name is not None:
        clean_name = data.name.strip()
        if clean_name.lower() != scale.name.lower():
            dup = (
                await db.scalars(
                    select(GradingScale).where(func.lower(GradingScale.name) == clean_name.lower())
                )
            ).first()
            if dup:
                raise HTTPException(
                    status_code=409,
                    detail=f"A grading scale named '{dup.name}' already exists.",
                )
        scale.name = clean_name
    if data.basis is not None:
        scale.basis = data.basis
    if data.bands is not None:
        scale.bands.clear()
        await db.flush()
        for b in data.bands:
            scale.bands.append(
                GradeBand(
                    scale_id=scale.id,
                    grade=b.grade,
                    min_value=b.min_value,
                    remark=b.remark,
                    grade_point=b.grade_point,
                    is_fail=b.is_fail,
                    sort_order=b.sort_order,
                )
            )
    await db.commit()
    invalidate_active_scheme_cache(db)
    return await _load_scale(db, scale.id)


@router.delete("/{scale_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_grading_scale(scale_id: int, db: AsyncSession = Depends(get_db)):
    scale = await _load_scale(db, scale_id)
    in_scheme = (
        await db.scalars(
            select(ResultScheme.id).where(ResultScheme.overall_scale_id == scale_id).limit(1)
        )
    ).first()
    in_subj = (
        await db.scalars(
            select(SchemeSubject.id).where(SchemeSubject.grade_scale_id == scale_id).limit(1)
        )
    ).first()
    if in_scheme or in_subj:
        raise HTTPException(
            status_code=409,
            detail="Cannot delete grading scale referenced by a result scheme",
        )
    await db.delete(scale)
    await db.commit()
    return None
