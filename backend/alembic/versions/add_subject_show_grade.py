"""Add scheme_subjects.show_grade column.

Structure-only migration (no INSERT, no UPDATE, no backfill).
Checks with the SQLAlchemy inspector whether the column already exists.

Revision ID: add_subject_show_grade
Revises: add_scheme_subject_groups
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_subject_show_grade"
down_revision: Union[str, None] = "add_scheme_subject_groups"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_names(table_name: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    if "show_grade" not in _column_names("scheme_subjects"):
        op.add_column(
            "scheme_subjects",
            sa.Column(
                "show_grade",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
        )


def downgrade() -> None:
    if "show_grade" in _column_names("scheme_subjects"):
        op.drop_column("scheme_subjects", "show_grade")
