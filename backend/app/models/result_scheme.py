from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.exam_type import ExamType
    from app.models.subject import Subject
    from app.models.teacher import Teacher


class GradingScale(Base):
    __tablename__ = "grading_scales"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    basis: Mapped[str] = mapped_column(
        String(10), nullable=False, default="PERCENT", server_default="PERCENT"
    )

    __table_args__ = (
        CheckConstraint("basis IN ('PERCENT','MARKS')", name="ck_grading_scales_basis"),
    )

    bands: Mapped[list["GradeBand"]] = relationship(
        "GradeBand",
        back_populates="scale",
        cascade="all, delete-orphan",
        order_by="GradeBand.sort_order",
        lazy="selectin",
    )


class GradeBand(Base):
    __tablename__ = "grade_bands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("grading_scales.id", ondelete="CASCADE"), nullable=False
    )
    grade: Mapped[str] = mapped_column(String(10), nullable=False)
    min_value: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    remark: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    grade_point: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 1), nullable=True)
    is_fail: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    sort_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )

    __table_args__ = (
        UniqueConstraint("scale_id", "grade", name="uq_band_grade"),
        UniqueConstraint("scale_id", "min_value", name="uq_band_min"),
    )

    scale: Mapped["GradingScale"] = relationship(
        "GradingScale", foreign_keys=[scale_id], back_populates="bands"
    )


class ResultScheme(Base):
    __tablename__ = "result_schemes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    class_name: Mapped[str] = mapped_column(String(50), nullable=False)
    academic_year: Mapped[str] = mapped_column(String(9), nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    overall_scale_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("grading_scales.id"), nullable=True
    )
    pass_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("35"), server_default="35"
    )
    percent_decimals: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=2, server_default="2"
    )
    rounding_mode: Mapped[str] = mapped_column(
        String(12), nullable=False, default="HALF_UP", server_default="HALF_UP"
    )
    rank_scope: Mapped[str] = mapped_column(
        String(10), nullable=False, default="SECTION", server_default="SECTION"
    )
    rank_basis: Mapped[str] = mapped_column(
        String(10), nullable=False, default="PERCENT", server_default="PERCENT"
    )
    rank_include_failed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    missing_source_policy: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="USE_AVAILABLE",
        server_default="USE_AVAILABLE",
    )
    change_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("teachers.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("class_name", "academic_year", "version", name="uq_scheme_version"),
        CheckConstraint(
            "status IN ('DRAFT','ACTIVE','ARCHIVED')", name="ck_result_schemes_status"
        ),
        CheckConstraint(
            "rounding_mode IN ('HALF_UP','HALF_EVEN','UP','DOWN')",
            name="ck_result_schemes_rounding_mode",
        ),
        CheckConstraint(
            "rank_scope IN ('SECTION','STANDARD')", name="ck_result_schemes_rank_scope"
        ),
        CheckConstraint(
            "rank_basis IN ('PERCENT','TOTAL')", name="ck_result_schemes_rank_basis"
        ),
        CheckConstraint(
            "missing_source_policy IN ('USE_AVAILABLE','TREAT_AS_ZERO','BLOCK')",
            name="ck_result_schemes_missing_source_policy",
        ),
        Index(
            "uq_one_active_scheme",
            "class_name",
            "academic_year",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
            sqlite_where=text("status = 'ACTIVE'"),
        ),
    )

    overall_scale: Mapped[Optional["GradingScale"]] = relationship(
        "GradingScale", foreign_keys=[overall_scale_id], lazy="select"
    )
    creator: Mapped[Optional["Teacher"]] = relationship(
        "Teacher", foreign_keys=[created_by], lazy="select"
    )
    exams: Mapped[list["SchemeExam"]] = relationship(
        "SchemeExam",
        back_populates="scheme",
        cascade="all, delete-orphan",
        order_by="SchemeExam.display_order",
        lazy="selectin",
    )
    subjects: Mapped[list["SchemeSubject"]] = relationship(
        "SchemeSubject",
        back_populates="scheme",
        cascade="all, delete-orphan",
        order_by="SchemeSubject.display_order",
        lazy="selectin",
    )
    subject_groups: Mapped[list["SchemeSubjectGroup"]] = relationship(
        "SchemeSubjectGroup",
        back_populates="scheme",
        cascade="all, delete-orphan",
        order_by="SchemeSubjectGroup.display_order, SchemeSubjectGroup.id",
        lazy="selectin",
    )


class SchemeSubjectGroup(Base):
    __tablename__ = "scheme_subject_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scheme_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("result_schemes.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    name_en: Mapped[str] = mapped_column(String(100), nullable=False)
    name_mr: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    counts_in_total: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    counts_in_pass: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    pass_percent: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    pass_marks: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    display_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )

    __table_args__ = (
        UniqueConstraint("scheme_id", "code", name="uq_subject_group"),
    )

    scheme: Mapped["ResultScheme"] = relationship(
        "ResultScheme", foreign_keys=[scheme_id], back_populates="subject_groups"
    )
    members: Mapped[list["SchemeSubject"]] = relationship(
        "SchemeSubject",
        back_populates="group",
        foreign_keys="SchemeSubject.group_id",
        lazy="select",
    )


class SchemeExam(Base):
    __tablename__ = "scheme_exams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scheme_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("result_schemes.id", ondelete="CASCADE"), nullable=False
    )
    exam_type_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("exam_types.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(8), nullable=False, default="DIRECT", server_default="DIRECT"
    )
    display_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    method: Mapped[Optional[str]] = mapped_column(String(25), nullable=True)
    normalize_to: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    best_of_n: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    subject_round_decimals: Mapped[Optional[int]] = mapped_column(
        SmallInteger, nullable=True
    )
    subject_round_mode: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    is_final: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    show_pass_fail: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    component_filter: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    subject_filter: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    grade_scale_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("grading_scales.id"), nullable=True
    )
    pass_marks: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)

    __table_args__ = (
        UniqueConstraint("scheme_id", "exam_type_id", name="uq_scheme_exam"),
        CheckConstraint("kind IN ('DIRECT','DERIVED')", name="ck_scheme_exams_kind"),
        CheckConstraint(
            "method IN ('AVERAGE_MARKS','SUM_MARKS','WEIGHTED_PERCENT','BEST_OF_N','LATEST','MAX','NORMALIZED_AVERAGE','COMPONENT_SUBSET')",
            name="ck_scheme_exams_method",
        ),
        Index(
            "uq_one_final_exam",
            "scheme_id",
            unique=True,
            postgresql_where=text("is_final"),
            sqlite_where=text("is_final = 1"),
        ),
    )

    scheme: Mapped["ResultScheme"] = relationship(
        "ResultScheme", foreign_keys=[scheme_id], back_populates="exams"
    )
    exam_type: Mapped["ExamType"] = relationship(
        "ExamType", foreign_keys=[exam_type_id], lazy="select"
    )
    grade_scale: Mapped[Optional["GradingScale"]] = relationship(
        "GradingScale", foreign_keys=[grade_scale_id], lazy="select"
    )
    components: Mapped[list["SchemeComponent"]] = relationship(
        "SchemeComponent",
        back_populates="scheme_exam",
        cascade="all, delete-orphan",
        order_by="SchemeComponent.display_order",
        lazy="selectin",
    )
    sources: Mapped[list["SchemeExamSource"]] = relationship(
        "SchemeExamSource",
        foreign_keys="SchemeExamSource.derived_exam_id",
        back_populates="derived_exam",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class SchemeExamSource(Base):
    __tablename__ = "scheme_exam_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    derived_exam_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scheme_exams.id", ondelete="CASCADE"), nullable=False
    )
    source_exam_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scheme_exams.id", ondelete="CASCADE"), nullable=False
    )
    weight: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)

    __table_args__ = (
        UniqueConstraint("derived_exam_id", "source_exam_id", name="uq_exam_source"),
        CheckConstraint("derived_exam_id <> source_exam_id", name="ck_not_self"),
    )

    derived_exam: Mapped["SchemeExam"] = relationship(
        "SchemeExam", foreign_keys=[derived_exam_id], back_populates="sources"
    )
    source_exam: Mapped["SchemeExam"] = relationship(
        "SchemeExam", foreign_keys=[source_exam_id], lazy="select"
    )


class SchemeSubject(Base):
    __tablename__ = "scheme_subjects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scheme_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("result_schemes.id", ondelete="CASCADE"), nullable=False
    )
    subject_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subjects.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(10), nullable=False, default="SCORED", server_default="SCORED"
    )
    slot_code: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    counts_in_total: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    max_marks: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    pass_percent: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    pass_marks: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    counts_in_pass: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    show_grade: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    group_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("scheme_subject_groups.id", ondelete="SET NULL"), nullable=True
    )
    grade_scale_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("grading_scales.id"), nullable=True
    )
    display_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )

    __table_args__ = (
        UniqueConstraint("scheme_id", "subject_id", name="uq_scheme_subject"),
        CheckConstraint(
            "kind IN ('SCORED','GRADE_ONLY')", name="ck_scheme_subjects_kind"
        ),
        Index("ix_scheme_subjects_group", "group_id"),
    )

    scheme: Mapped["ResultScheme"] = relationship(
        "ResultScheme", foreign_keys=[scheme_id], back_populates="subjects"
    )
    subject: Mapped["Subject"] = relationship(
        "Subject", foreign_keys=[subject_id], lazy="select"
    )
    grade_scale: Mapped[Optional["GradingScale"]] = relationship(
        "GradingScale", foreign_keys=[grade_scale_id], lazy="select"
    )
    group: Mapped[Optional["SchemeSubjectGroup"]] = relationship(
        "SchemeSubjectGroup", foreign_keys=[group_id], back_populates="members"
    )


class StudentSubjectEnrollment(Base):
    __tablename__ = "student_subject_enrollments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    academic_year: Mapped[str] = mapped_column(String(9), nullable=False)
    subject_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subjects.id"), nullable=False
    )
    slot_code: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    __table_args__ = (
        UniqueConstraint("student_id", "academic_year", "subject_id", name="uq_enrollment"),
        Index("ix_enrollment_year_subject", "academic_year", "subject_id"),
    )


class SchemeComponent(Base):
    __tablename__ = "scheme_components"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scheme_exam_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scheme_exams.id", ondelete="CASCADE"), nullable=False
    )
    subject_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subjects.id"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    display_label: Mapped[str] = mapped_column(String(80), nullable=False)
    max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    counted_max: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    pass_min: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2), nullable=True)
    include_in_total: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    include_in_pass: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    is_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    display_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )

    __table_args__ = (
        UniqueConstraint(
            "scheme_exam_id", "subject_id", "code", name="uq_scheme_component"
        ),
        CheckConstraint("max_marks > 0", name="ck_scheme_components_max_marks"),
    )

    scheme_exam: Mapped["SchemeExam"] = relationship(
        "SchemeExam", foreign_keys=[scheme_exam_id], back_populates="components"
    )
    subject: Mapped["Subject"] = relationship(
        "Subject", foreign_keys=[subject_id], lazy="select"
    )
