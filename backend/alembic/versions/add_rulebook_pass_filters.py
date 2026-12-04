"""Add subject/exam pass rules, filters, COMPONENT_SUBSET, and student_subject_enrollments.

Structure-only migration (no INSERT, no UPDATE, no backfill).

Revision ID: add_rulebook_pass_filters
Revises: add_result_rulebook_tables
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_rulebook_pass_filters"
down_revision: Union[str, None] = "add_result_rulebook_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_METHODS = (
    "method IN ('AVERAGE_MARKS','SUM_MARKS','WEIGHTED_PERCENT',"
    "'BEST_OF_N','LATEST','MAX','NORMALIZED_AVERAGE')"
)
_NEW_METHODS = (
    "method IN ('AVERAGE_MARKS','SUM_MARKS','WEIGHTED_PERCENT',"
    "'BEST_OF_N','LATEST','MAX','NORMALIZED_AVERAGE','COMPONENT_SUBSET')"
)


def upgrade() -> None:
    # Step 1: subject-level pass rules
    with op.batch_alter_table("scheme_subjects") as batch_op:
        batch_op.add_column(
            sa.Column("pass_marks", sa.Numeric(precision=6, scale=2), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "counts_in_pass",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            )
        )

    # Step 2 & 3: exam-level additions + updated method check constraint
    with op.batch_alter_table("scheme_exams") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_final",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column("component_filter", sa.String(length=200), nullable=True)
        )
        batch_op.add_column(
            sa.Column("subject_filter", sa.String(length=500), nullable=True)
        )
        batch_op.add_column(sa.Column("grade_scale_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("pass_marks", sa.Numeric(precision=6, scale=2), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_scheme_exams_grade_scale_id",
            "grading_scales",
            ["grade_scale_id"],
            ["id"],
        )
        batch_op.drop_constraint("ck_scheme_exams_method", type_="check")
        batch_op.create_check_constraint("ck_scheme_exams_method", _NEW_METHODS)

    op.create_index(
        "uq_one_final_exam",
        "scheme_exams",
        ["scheme_id"],
        unique=True,
        postgresql_where=sa.text("is_final"),
        sqlite_where=sa.text("is_final = 1"),
    )

    # Step 4: alternate subjects (Hindi or Sanskrit)
    op.create_table(
        "student_subject_enrollments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("academic_year", sa.String(length=9), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("slot_code", sa.String(length=30), nullable=True),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("student_id", "academic_year", "subject_id", name="uq_enrollment"),
    )
    op.create_index(
        "ix_enrollment_year_subject",
        "student_subject_enrollments",
        ["academic_year", "subject_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_enrollment_year_subject", table_name="student_subject_enrollments")
    op.drop_table("student_subject_enrollments")

    op.drop_index("uq_one_final_exam", table_name="scheme_exams")

    with op.batch_alter_table("scheme_exams") as batch_op:
        batch_op.drop_constraint("ck_scheme_exams_method", type_="check")
        batch_op.create_check_constraint("ck_scheme_exams_method", _OLD_METHODS)
        batch_op.drop_constraint("fk_scheme_exams_grade_scale_id", type_="foreignkey")
        batch_op.drop_column("pass_marks")
        batch_op.drop_column("grade_scale_id")
        batch_op.drop_column("subject_filter")
        batch_op.drop_column("component_filter")
        batch_op.drop_column("is_final")

    with op.batch_alter_table("scheme_subjects") as batch_op:
        batch_op.drop_column("counts_in_pass")
        batch_op.drop_column("pass_marks")

