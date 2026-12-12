"""Add show_pass_fail column to scheme_exams.

Structure-only migration (no INSERT, no UPDATE, no backfill).
Checks via SQLAlchemy inspector so it is safe if the column already exists.

Revision ID: add_exam_show_pass_fail
Revises: add_rulebook_pass_filters
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_exam_show_pass_fail"
down_revision: Union[str, None] = "add_rulebook_pass_filters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _scheme_exam_columns() -> set[str]:
    bind = op.get_bind()
    return {col["name"] for col in sa.inspect(bind).get_columns("scheme_exams")}


def upgrade() -> None:
    if "show_pass_fail" not in _scheme_exam_columns():
        with op.batch_alter_table("scheme_exams") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "show_pass_fail",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.true(),
                )
            )


def downgrade() -> None:
    if "show_pass_fail" in _scheme_exam_columns():
        with op.batch_alter_table("scheme_exams") as batch_op:
            batch_op.drop_column("show_pass_fail")
