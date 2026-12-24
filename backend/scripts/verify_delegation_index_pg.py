"""Verify task_delegations partial unique index on PostgreSQL.

Refuses to run unless --expected-host matches the hostname in DATABASE_URL.
Usage:
    python scripts/verify_delegation_index_pg.py --expected-host <db-host>
"""
import argparse
import asyncio
import sys
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings


async def verify(expected_host: str) -> None:
    parsed = urlsplit(settings.DATABASE_URL)
    actual_host = parsed.hostname or ""
    if actual_host != expected_host:
        print(
            f"Refusing to run: DATABASE_URL host '{actual_host}' != --expected-host '{expected_host}'",
            file=sys.stderr,
        )
        sys.exit(2)

    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    async with engine.begin() as conn:
        # Pick any two active teachers + one admin (read-only) to test inside a rolled-back savepoint
        rows = (
            await conn.execute(
                text("SELECT id, role FROM teachers ORDER BY id LIMIT 10")
            )
        ).all()
        if len(rows) < 2:
            print("Need at least 2 rows in teachers to test index.", file=sys.stderr)
            sys.exit(1)

        t1, t2 = rows[0][0], rows[1][0]
        await conn.execute(
            text(
                "INSERT INTO task_delegations (module_key, teacher_id, assigned_by_id) "
                "VALUES ('__PG_TEST__', :t1, :t1)"
            ),
            {"t1": t1},
        )
        try:
            await conn.execute(
                text(
                    "INSERT INTO task_delegations (module_key, teacher_id, assigned_by_id) "
                    "VALUES ('__PG_TEST__', :t2, :t1)"
                ),
                {"t2": t2, "t1": t1},
            )
            raise AssertionError("Partial unique index did NOT block second active row!")
        except IntegrityError:
            print("PASS: Postgres partial unique index rejected second active holder.")
        finally:
            await conn.rollback()

    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-host", required=True)
    args = parser.parse_args()
    asyncio.run(verify(args.expected_host))
