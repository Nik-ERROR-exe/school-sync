"""Add task_delegations table and partial indexes.

Structure-only migration (no INSERT, no UPDATE, no backfill).

Revision ID: add_task_delegations
Revises: add_exam_show_pass_fail
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_task_delegations"
down_revision: Union[str, None] = "add_exam_show_pass_fail"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "task_delegations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("module_key", sa.String(length=32), nullable=False),
        sa.Column("teacher_id", sa.Integer(), nullable=False),
        sa.Column("assigned_by_id", sa.Integer(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_by_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assigned_by_id"], ["teachers.id"]),
        sa.ForeignKeyConstraint(["revoked_by_id"], ["teachers.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "uq_active_delegation_per_module",
        "task_delegations",
        ["module_key"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
        sqlite_where=sa.text("revoked_at IS NULL"),
    )

    op.create_index(
        "ix_delegation_teacher_active",
        "task_delegations",
        ["teacher_id"],
        unique=False,
        postgresql_where=sa.text("revoked_at IS NULL"),
        sqlite_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_delegation_teacher_active", table_name="task_delegations")
    op.drop_index("uq_active_delegation_per_module", table_name="task_delegations")
    op.drop_table("task_delegations")
