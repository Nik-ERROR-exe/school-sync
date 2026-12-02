"""Verification script for rulebook migration and data backfill.

Prints:
- standards migrated (distinct class_name in result_schemes)
- parts copied (scheme_components count vs subject_exam_components count)
- results without scheme_id (must be 0)
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Allow running directly as `python scripts/check_rulebook_migration.py`
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select
from app.database import AsyncSessionLocal
from app.models.result import Result
from app.models.result_scheme import ResultScheme, SchemeComponent
from app.models.subject_exam_component import SubjectExamComponent


async def check_migration() -> int:
    async with AsyncSessionLocal() as db:
        standards_migrated = (
            await db.scalar(select(func.count(func.distinct(ResultScheme.class_name))))
        ) or 0
        parts_copied = (
            await db.scalar(select(func.count(SchemeComponent.id)))
        ) or 0
        sec_total = (
            await db.scalar(select(func.count(SubjectExamComponent.id)))
        ) or 0
        results_without_scheme = (
            await db.scalar(
                select(func.count(Result.id)).where(Result.scheme_id.is_(None))
            )
        ) or 0

    print(f"standards migrated: {standards_migrated}")
    print(f"parts copied: {parts_copied} (subject_exam_components: {sec_total})")
    print(f"results without scheme_id: {results_without_scheme}")

    ok = (parts_copied == sec_total) and (results_without_scheme == 0)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(check_migration()))
