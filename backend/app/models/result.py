from __future__ import annotations

from datetime import datetime               # <-- NEW import
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, Integer, Numeric, String, ForeignKey, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.student import Student
    from app.models.subject import Subject
    from app.models.exam_type import ExamType
    from app.models.teacher import Teacher
    from app.models.result_component import ResultComponent
    from app.models.school_class import SchoolClass
    from app.models.result_scheme import ResultScheme


class Result(Base):
    __tablename__ = "results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True, nullable=False)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), index=True, nullable=False)
    exam_type_id: Mapped[int] = mapped_column(ForeignKey("exam_types.id"), index=True, nullable=False)
    class_id: Mapped[Optional[int]] = mapped_column(ForeignKey("classes.id"), index=True, nullable=True)

    # Storage optimization: compact numeric types (5,2) for marks, short grade code.
    marks_obtained: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    total_marks: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=100.0, nullable=False)
    percentage: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    grade: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", index=True, nullable=False
    )  # 'pending', 'submitted', 'approved'

    # Rulebook metadata (nullable for backward compatibility with pre-rulebook rows)
    scheme_id: Mapped[Optional[int]] = mapped_column(ForeignKey("result_schemes.id"), nullable=True)
    academic_year: Mapped[Optional[str]] = mapped_column(String(9), nullable=True)
    result_status: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    remark: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    is_overridden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    computed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    submitted_by_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"), nullable=False)
    approved_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("teachers.id"), nullable=True)

    # --- NEW columns ---
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # ---------- Relationships (decoupled, no back_populates) ----------
    student: Mapped["Student"] = relationship(
        "Student",
        foreign_keys=[student_id],
        lazy="select"
    )
    subject: Mapped["Subject"] = relationship(
        "Subject",
        foreign_keys=[subject_id],
        lazy="select"
    )
    exam_type: Mapped["ExamType"] = relationship(
        "ExamType",
        foreign_keys=[exam_type_id],
        lazy="select"
    )
    submitted_by: Mapped["Teacher"] = relationship(
        "Teacher",
        foreign_keys=[submitted_by_id],
        lazy="select"
    )
    approved_by: Mapped[Optional["Teacher"]] = relationship(
        "Teacher",
        foreign_keys=[approved_by_id],
        lazy="select"
    )
    components: Mapped[list["ResultComponent"]] = relationship(
        "ResultComponent",
        back_populates="result",
        cascade="all, delete-orphan",
        lazy="selectin",
    )