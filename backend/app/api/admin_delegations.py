import logging
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.exceptions import ConflictException
from app.core.modules import ModuleKey
from app.database import get_db
from app.models.task_delegation import TaskDelegation
from app.models.teacher import Teacher
from app.schemas.delegation import (
    DelegationAssignRequest,
    DelegationHistoryItem,
    DelegationHistoryResponse,
    DelegationHolderInfo,
    ModuleDelegationResponse,
)

logger = logging.getLogger("uvicorn.error")

router = APIRouter(
    prefix="/admin/delegations",
    tags=["Admin - Task Delegations"],
    dependencies=[Depends(require_admin)],
)


@router.get("/", response_model=List[ModuleDelegationResponse])
async def list_delegations(db: AsyncSession = Depends(get_db)):
    """Return every ModuleKey with its current active holder (or null)."""
    stmt = (
        select(TaskDelegation, Teacher)
        .join(Teacher, TaskDelegation.teacher_id == Teacher.id)
        .where(
            TaskDelegation.revoked_at.is_(None),
            Teacher.status == "ACTIVE",
            Teacher.role == "TEACHER",
        )
    )
    rows = (await db.execute(stmt)).all()
    active_by_module = {deleg.module_key: (deleg, teacher) for deleg, teacher in rows}

    result: List[ModuleDelegationResponse] = []
    for mod in ModuleKey:
        entry = active_by_module.get(mod.value)
        if entry:
            deleg, teacher = entry
            holder = DelegationHolderInfo(
                id=teacher.id,
                name=teacher.name,
                teacher_id=teacher.teacher_id,
                assigned_at=deleg.assigned_at,
                note=deleg.note,
            )
        else:
            holder = None
        result.append(ModuleDelegationResponse(module_key=mod, holder=holder))
    return result


@router.get("/history", response_model=DelegationHistoryResponse)
async def list_delegation_history(
    module_key: Optional[ModuleKey] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Return paginated audit history of task delegations."""
    count_stmt = select(func.count(TaskDelegation.id))
    stmt = select(TaskDelegation)
    if module_key is not None:
        count_stmt = count_stmt.where(TaskDelegation.module_key == module_key.value)
        stmt = stmt.where(TaskDelegation.module_key == module_key.value)

    total = (await db.execute(count_stmt)).scalar() or 0
    rows = (
        await db.execute(
            stmt.order_by(TaskDelegation.assigned_at.desc(), TaskDelegation.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars().all()

    teacher_ids = set()
    for r in rows:
        teacher_ids.add(r.teacher_id)
        teacher_ids.add(r.assigned_by_id)
        if r.revoked_by_id is not None:
            teacher_ids.add(r.revoked_by_id)

    teachers_by_id = {}
    if teacher_ids:
        t_rows = (
            await db.execute(select(Teacher).where(Teacher.id.in_(teacher_ids)))
        ).scalars().all()
        teachers_by_id = {t.id: t for t in t_rows}

    items = []
    for r in rows:
        target = teachers_by_id.get(r.teacher_id)
        assigner = teachers_by_id.get(r.assigned_by_id)
        revoker = teachers_by_id.get(r.revoked_by_id) if r.revoked_by_id else None
        items.append(
            DelegationHistoryItem(
                id=r.id,
                module_key=r.module_key,
                teacher_id=r.teacher_id,
                teacher_name=target.name if target else None,
                teacher_code=target.teacher_id if target else None,
                assigned_by_id=r.assigned_by_id,
                assigned_by_name=assigner.name if assigner else None,
                assigned_at=r.assigned_at,
                revoked_at=r.revoked_at,
                revoked_by_id=r.revoked_by_id,
                revoked_by_name=revoker.name if revoker else None,
                note=r.note,
            )
        )

    return DelegationHistoryResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
    )


@router.put("/{module_key}", response_model=ModuleDelegationResponse)
async def assign_delegation(
    module_key: ModuleKey,
    body: DelegationAssignRequest,
    current_admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Assign or atomically reassign a module to an ACTIVE TEACHER."""
    target = (
        await db.execute(select(Teacher).where(Teacher.id == body.teacher_id))
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target teacher not found.",
        )
    if target.role != "TEACHER" or target.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only ACTIVE users with role TEACHER can be delegated a module.",
        )

    now = datetime.utcnow()
    existing_active = (
        await db.execute(
            select(TaskDelegation).where(
                TaskDelegation.module_key == module_key.value,
                TaskDelegation.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    action = "reassign" if existing_active else "assign"
    prev_teacher_id = existing_active.teacher_id if existing_active else None

    if existing_active:
        existing_active.revoked_at = now
        existing_active.revoked_by_id = current_admin.id
        await db.flush()

    new_delegation = TaskDelegation(
        module_key=module_key.value,
        teacher_id=target.id,
        assigned_by_id=current_admin.id,
        assigned_at=now,
        note=body.note,
    )
    db.add(new_delegation)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ConflictException(
            f"Module '{module_key.value}' already has an active delegation."
        )

    await db.refresh(new_delegation)

    logger.info(
        "TaskDelegation %s: admin_id=%s (%s) module=%s teacher_id=%s (%s) prev_teacher_id=%s at=%s",
        action,
        current_admin.id,
        current_admin.email,
        module_key.value,
        target.id,
        target.email,
        prev_teacher_id,
        now.isoformat(),
    )

    return ModuleDelegationResponse(
        module_key=module_key,
        holder=DelegationHolderInfo(
            id=target.id,
            name=target.name,
            teacher_id=target.teacher_id,
            assigned_at=new_delegation.assigned_at,
            note=new_delegation.note,
        ),
    )


@router.delete("/{module_key}")
async def revoke_delegation(
    module_key: ModuleKey,
    current_admin: Teacher = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Revoke the active delegation for a module (soft-revoke with timestamp)."""
    existing_active = (
        await db.execute(
            select(TaskDelegation).where(
                TaskDelegation.module_key == module_key.value,
                TaskDelegation.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if not existing_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No active delegation found for module '{module_key.value}'.",
        )

    now = datetime.utcnow()
    existing_active.revoked_at = now
    existing_active.revoked_by_id = current_admin.id
    await db.commit()

    logger.info(
        "TaskDelegation revoke: admin_id=%s (%s) module=%s teacher_id=%s at=%s",
        current_admin.id,
        current_admin.email,
        module_key.value,
        existing_active.teacher_id,
        now.isoformat(),
    )

    return {
        "message": f"Delegation for '{module_key.value}' revoked.",
        "module_key": module_key.value,
    }
