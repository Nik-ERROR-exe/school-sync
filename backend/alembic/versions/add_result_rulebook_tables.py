"""Add result rulebook tables and nullable/status columns on results.

Structure-only migration (no INSERT, no UPDATE, no backfill).

Revision ID: add_result_rulebook_tables
Revises: 34d1aec7bf86
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "add_result_rulebook_tables"
down_revision: Union[str, None] = "34d1aec7bf86"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "grading_scales",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "basis",
            sa.String(length=10),
            nullable=False,
            server_default="PERCENT",
        ),
        sa.CheckConstraint("basis IN ('PERCENT','MARKS')", name="ck_grading_scales_basis"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )

    op.create_table(
        "grade_bands",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scale_id", sa.Integer(), nullable=False),
        sa.Column("grade", sa.String(length=10), nullable=False),
        sa.Column("min_value", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("remark", sa.String(length=100), nullable=True),
        sa.Column("grade_point", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column(
            "is_fail",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "sort_order",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.ForeignKeyConstraint(["scale_id"], ["grading_scales.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scale_id", "grade", name="uq_band_grade"),
        sa.UniqueConstraint("scale_id", "min_value", name="uq_band_min"),
    )

    op.create_table(
        "result_schemes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("class_name", sa.String(length=50), nullable=False),
        sa.Column("academic_year", sa.String(length=9), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("name", sa.String(length=150), nullable=True),
        sa.Column(
            "status",
            sa.String(length=10),
            nullable=False,
            server_default="DRAFT",
        ),
        sa.Column("overall_scale_id", sa.Integer(), nullable=True),
        sa.Column(
            "pass_percent",
            sa.Numeric(precision=5, scale=2),
            nullable=False,
            server_default=sa.text("35"),
        ),
        sa.Column(
            "percent_decimals",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("2"),
        ),
        sa.Column(
            "rounding_mode",
            sa.String(length=12),
            nullable=False,
            server_default="HALF_UP",
        ),
        sa.Column(
            "rank_scope",
            sa.String(length=10),
            nullable=False,
            server_default="SECTION",
        ),
        sa.Column(
            "rank_basis",
            sa.String(length=10),
            nullable=False,
            server_default="PERCENT",
        ),
        sa.Column(
            "rank_include_failed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "missing_source_policy",
            sa.String(length=20),
            nullable=False,
            server_default="USE_AVAILABLE",
        ),
        sa.Column("change_note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("activated_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "status IN ('DRAFT','ACTIVE','ARCHIVED')", name="ck_result_schemes_status"
        ),
        sa.CheckConstraint(
            "rounding_mode IN ('HALF_UP','HALF_EVEN','UP','DOWN')",
            name="ck_result_schemes_rounding_mode",
        ),
        sa.CheckConstraint(
            "rank_scope IN ('SECTION','STANDARD')", name="ck_result_schemes_rank_scope"
        ),
        sa.CheckConstraint(
            "rank_basis IN ('PERCENT','TOTAL')", name="ck_result_schemes_rank_basis"
        ),
        sa.CheckConstraint(
            "missing_source_policy IN ('USE_AVAILABLE','TREAT_AS_ZERO','BLOCK')",
            name="ck_result_schemes_missing_source_policy",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["teachers.id"]),
        sa.ForeignKeyConstraint(["overall_scale_id"], ["grading_scales.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "class_name", "academic_year", "version", name="uq_scheme_version"
        ),
    )

    op.create_index(
        "uq_one_active_scheme",
        "result_schemes",
        ["class_name", "academic_year"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
        sqlite_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "scheme_exams",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scheme_id", sa.Integer(), nullable=False),
        sa.Column("exam_type_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.String(length=8),
            nullable=False,
            server_default="DIRECT",
        ),
        sa.Column(
            "display_order",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("method", sa.String(length=25), nullable=True),
        sa.Column("normalize_to", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("best_of_n", sa.SmallInteger(), nullable=True),
        sa.Column("subject_round_decimals", sa.SmallInteger(), nullable=True),
        sa.Column("subject_round_mode", sa.String(length=12), nullable=True),
        sa.CheckConstraint("kind IN ('DIRECT','DERIVED')", name="ck_scheme_exams_kind"),
        sa.CheckConstraint(
            "method IN ('AVERAGE_MARKS','SUM_MARKS','WEIGHTED_PERCENT','BEST_OF_N','LATEST','MAX','NORMALIZED_AVERAGE')",
            name="ck_scheme_exams_method",
        ),
        sa.ForeignKeyConstraint(["exam_type_id"], ["exam_types.id"]),
        sa.ForeignKeyConstraint(["scheme_id"], ["result_schemes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scheme_id", "exam_type_id", name="uq_scheme_exam"),
    )

    op.create_table(
        "scheme_exam_sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("derived_exam_id", sa.Integer(), nullable=False),
        sa.Column("source_exam_id", sa.Integer(), nullable=False),
        sa.Column("weight", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.CheckConstraint("derived_exam_id <> source_exam_id", name="ck_not_self"),
        sa.ForeignKeyConstraint(
            ["derived_exam_id"], ["scheme_exams.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_exam_id"], ["scheme_exams.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("derived_exam_id", "source_exam_id", name="uq_exam_source"),
    )

    op.create_table(
        "scheme_subjects",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scheme_id", sa.Integer(), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.String(length=10),
            nullable=False,
            server_default="SCORED",
        ),
        sa.Column("slot_code", sa.String(length=30), nullable=True),
        sa.Column(
            "counts_in_total",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("max_marks", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("pass_percent", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("grade_scale_id", sa.Integer(), nullable=True),
        sa.Column(
            "display_order",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.CheckConstraint(
            "kind IN ('SCORED','GRADE_ONLY')", name="ck_scheme_subjects_kind"
        ),
        sa.ForeignKeyConstraint(["grade_scale_id"], ["grading_scales.id"]),
        sa.ForeignKeyConstraint(["scheme_id"], ["result_schemes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scheme_id", "subject_id", name="uq_scheme_subject"),
    )

    op.create_table(
        "scheme_components",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scheme_exam_id", sa.Integer(), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("display_label", sa.String(length=80), nullable=False),
        sa.Column("max_marks", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("counted_max", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("pass_min", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column(
            "include_in_total",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "include_in_pass",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "is_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "display_order",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.CheckConstraint("max_marks > 0", name="ck_scheme_components_max_marks"),
        sa.ForeignKeyConstraint(
            ["scheme_exam_id"], ["scheme_exams.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scheme_exam_id", "subject_id", "code", name="uq_scheme_component"
        ),
    )

    # Step 2: alterations to existing result_components and results
    with op.batch_alter_table("result_components") as batch_op:
        batch_op.alter_column(
            "component_code",
            existing_type=sa.String(length=20),
            type_=sa.String(length=30),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "marks_obtained",
            existing_type=sa.Numeric(precision=5, scale=2),
            nullable=True,
        )
        batch_op.add_column(
            sa.Column(
                "mark_status",
                sa.String(length=12),
                nullable=False,
                server_default="ENTERED",
            )
        )
        batch_op.create_check_constraint(
            "ck_result_components_mark_status",
            "mark_status IN ('ENTERED','ABSENT','EXEMPT','NOT_ENTERED')",
        )

    with op.batch_alter_table("results") as batch_op:
        batch_op.alter_column(
            "grade",
            existing_type=sa.String(length=4),
            nullable=True,
        )
        batch_op.alter_column(
            "percentage",
            existing_type=sa.Numeric(precision=5, scale=2),
            nullable=True,
        )
        batch_op.add_column(sa.Column("scheme_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("academic_year", sa.String(length=9), nullable=True)
        )
        batch_op.add_column(
            sa.Column("result_status", sa.String(length=12), nullable=True)
        )
        batch_op.add_column(sa.Column("remark", sa.String(length=100), nullable=True))
        batch_op.add_column(
            sa.Column(
                "is_overridden",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(sa.Column("computed_at", sa.DateTime(), nullable=True))
        batch_op.create_foreign_key(
            "fk_results_scheme_id", "result_schemes", ["scheme_id"], ["id"]
        )


def downgrade() -> None:
    # Note: grade, percentage and marks_obtained stay nullable after rollback.
    # Restoring NOT NULL fails if any row holds NULL there.
    with op.batch_alter_table("results") as batch_op:
        batch_op.drop_constraint("fk_results_scheme_id", type_="foreignkey")
        batch_op.drop_column("computed_at")
        batch_op.drop_column("is_overridden")
        batch_op.drop_column("remark")
        batch_op.drop_column("result_status")
        batch_op.drop_column("academic_year")
        batch_op.drop_column("scheme_id")

    with op.batch_alter_table("result_components") as batch_op:
        batch_op.drop_constraint("ck_result_components_mark_status", type_="check")
        batch_op.drop_column("mark_status")

    op.drop_table("scheme_components")
    op.drop_table("scheme_subjects")
    op.drop_table("scheme_exam_sources")
    op.drop_table("scheme_exams")
    op.drop_index("uq_one_active_scheme", table_name="result_schemes")
    op.drop_table("result_schemes")
    op.drop_table("grade_bands")
    op.drop_table("grading_scales")
