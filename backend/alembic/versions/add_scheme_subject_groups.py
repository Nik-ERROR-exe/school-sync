"""Add scheme_subject_groups table and scheme_subjects.group_id column.

Structure-only migration (no INSERT, no UPDATE, no backfill).
Checks with the SQLAlchemy inspector whether table, column, and index already exist.

Revision ID: add_scheme_subject_groups
Revises: add_exam_show_pass_fail
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_scheme_subject_groups"
down_revision: Union[str, None] = "add_task_delegations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _column_names(table_name: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def _index_names(table_name: str) -> set[str]:
    return {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes(table_name) if idx.get("name")}


def _fk_names(table_name: str) -> set[str]:
    return {fk["name"] for fk in sa.inspect(op.get_bind()).get_foreign_keys(table_name) if fk.get("name")}


def upgrade() -> None:
    if not _table_exists("scheme_subject_groups"):
        op.create_table(
            "scheme_subject_groups",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("scheme_id", sa.Integer(), nullable=False),
            sa.Column("code", sa.String(length=30), nullable=False),
            sa.Column("name_en", sa.String(length=100), nullable=False),
            sa.Column("name_mr", sa.String(length=100), nullable=True),
            sa.Column(
                "counts_in_total",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
            sa.Column(
                "counts_in_pass",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
            sa.Column("pass_percent", sa.Numeric(precision=5, scale=2), nullable=True),
            sa.Column("pass_marks", sa.Numeric(precision=6, scale=2), nullable=True),
            sa.Column(
                "display_order",
                sa.SmallInteger(),
                nullable=False,
                server_default=sa.text("0"),
            ),
            sa.ForeignKeyConstraint(
                ["scheme_id"],
                ["result_schemes.id"],
                name="fk_scheme_subject_groups_scheme_id",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("scheme_id", "code", name="uq_subject_group"),
        )

    if "group_id" not in _column_names("scheme_subjects"):
        with op.batch_alter_table("scheme_subjects") as batch_op:
            batch_op.add_column(sa.Column("group_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                "fk_scheme_subjects_group_id",
                "scheme_subject_groups",
                ["group_id"],
                ["id"],
                ondelete="SET NULL",
            )

    if "ix_scheme_subjects_group" not in _index_names("scheme_subjects"):
        op.create_index("ix_scheme_subjects_group", "scheme_subjects", ["group_id"])


def downgrade() -> None:
    if "ix_scheme_subjects_group" in _index_names("scheme_subjects"):
        op.drop_index("ix_scheme_subjects_group", table_name="scheme_subjects")

    if "group_id" in _column_names("scheme_subjects"):
        fks = _fk_names("scheme_subjects")
        with op.batch_alter_table("scheme_subjects") as batch_op:
            if "fk_scheme_subjects_group_id" in fks:
                batch_op.drop_constraint("fk_scheme_subjects_group_id", type_="foreignkey")
            batch_op.drop_column("group_id")

    if _table_exists("scheme_subject_groups"):
        op.drop_table("scheme_subject_groups")
