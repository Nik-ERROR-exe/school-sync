from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.schemas.grading_scale import GradingScaleResponse


class SchemeExamSourceInput(BaseModel):
    source_exam_type_id: int
    weight: Optional[Decimal] = None


class SchemeExamSourceResponse(BaseModel):
    id: int
    derived_exam_id: int
    source_exam_id: int
    source_exam_type_id: Optional[int] = None
    weight: Optional[Decimal] = None

    model_config = {"from_attributes": True}


class SchemeComponentInput(BaseModel):
    subject_id: int
    code: str = Field(..., max_length=30)
    display_label: str = Field(..., max_length=80)
    max_marks: Decimal = Field(..., gt=0)
    counted_max: Optional[Decimal] = None
    pass_min: Optional[Decimal] = None
    include_in_total: bool = True
    include_in_pass: bool = True
    is_required: bool = True
    display_order: int = 0


class SchemeComponentResponse(SchemeComponentInput):
    id: int
    scheme_exam_id: int

    model_config = {"from_attributes": True}


class SchemeExamInput(BaseModel):
    exam_type_id: int
    kind: str = Field(default="DIRECT", pattern="^(DIRECT|DERIVED)$")
    display_order: int = 0
    method: Optional[str] = None
    normalize_to: Optional[Decimal] = None
    best_of_n: Optional[int] = None
    subject_round_decimals: Optional[int] = None
    subject_round_mode: Optional[str] = None
    is_final: bool = False
    show_pass_fail: bool = True
    component_filter: Optional[str] = Field(default=None, max_length=200)
    subject_filter: Optional[str] = Field(default=None, max_length=500)
    grade_scale_id: Optional[int] = None
    pass_marks: Optional[Decimal] = None
    sources: List[SchemeExamSourceInput] = Field(default_factory=list)


class SchemeExamResponse(BaseModel):
    id: int
    scheme_id: int
    exam_type_id: int
    kind: str
    display_order: int
    method: Optional[str] = None
    normalize_to: Optional[Decimal] = None
    best_of_n: Optional[int] = None
    subject_round_decimals: Optional[int] = None
    subject_round_mode: Optional[str] = None
    is_final: bool = False
    show_pass_fail: bool = True
    component_filter: Optional[str] = None
    subject_filter: Optional[str] = None
    grade_scale_id: Optional[int] = None
    pass_marks: Optional[Decimal] = None
    sources: List[SchemeExamSourceResponse] = Field(default_factory=list)
    components: List[SchemeComponentResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class SchemeSubjectInput(BaseModel):
    subject_id: int
    kind: str = Field(default="SCORED", pattern="^(SCORED|GRADE_ONLY)$")
    slot_code: Optional[str] = Field(default=None, max_length=30)
    counts_in_total: bool = True
    max_marks: Optional[Decimal] = None
    pass_percent: Optional[Decimal] = None
    pass_marks: Optional[Decimal] = None
    counts_in_pass: bool = True
    show_grade: bool = True
    grade_scale_id: Optional[int] = None
    group_id: Optional[int] = None
    display_order: int = 0


class SchemeSubjectResponse(SchemeSubjectInput):
    id: int
    scheme_id: int

    model_config = {"from_attributes": True}


class SchemeSubjectGroupCreate(BaseModel):
    code: str = Field(..., min_length=1, max_length=30)
    name_en: str = Field(..., min_length=1, max_length=100)
    name_mr: Optional[str] = Field(default=None, max_length=100)
    counts_in_total: bool = True
    counts_in_pass: bool = True
    pass_percent: Optional[Decimal] = None
    pass_marks: Optional[Decimal] = None
    display_order: int = 0
    member_subject_ids: Optional[List[int]] = None


class SchemeSubjectGroupUpdate(BaseModel):
    code: Optional[str] = Field(default=None, min_length=1, max_length=30)
    name_en: Optional[str] = Field(default=None, min_length=1, max_length=100)
    name_mr: Optional[str] = Field(default=None, max_length=100)
    counts_in_total: Optional[bool] = None
    counts_in_pass: Optional[bool] = None
    pass_percent: Optional[Decimal] = None
    pass_marks: Optional[Decimal] = None
    display_order: Optional[int] = None
    member_subject_ids: Optional[List[int]] = None


class SchemeSubjectGroupResponse(BaseModel):
    id: int
    scheme_id: int
    code: str
    name_en: str
    name_mr: Optional[str] = None
    counts_in_total: bool = True
    counts_in_pass: bool = True
    pass_percent: Optional[Decimal] = None
    pass_marks: Optional[Decimal] = None
    display_order: int = 0

    model_config = {"from_attributes": True}


class ResultSchemeCreate(BaseModel):
    class_name: str = Field(..., max_length=50)
    academic_year: Optional[str] = Field(default=None, max_length=9)
    name: Optional[str] = Field(default=None, max_length=150)
    overall_scale_id: Optional[int] = None
    pass_percent: Decimal = Decimal("35")
    percent_decimals: int = 2
    rounding_mode: str = Field(default="HALF_UP", pattern="^(HALF_UP|HALF_EVEN|UP|DOWN)$")
    rank_scope: str = Field(default="SECTION", pattern="^(SECTION|STANDARD)$")
    rank_basis: str = Field(default="PERCENT", pattern="^(PERCENT|TOTAL)$")
    rank_include_failed: bool = True
    missing_source_policy: str = Field(
        default="USE_AVAILABLE", pattern="^(USE_AVAILABLE|TREAT_AS_ZERO|BLOCK)$"
    )
    change_note: Optional[str] = None


class QuickSetupRequest(BaseModel):
    class_name: str = Field(..., min_length=1, max_length=50)
    academic_year: Optional[str] = Field(default=None, max_length=9)


class ResultSchemeUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=150)
    overall_scale_id: Optional[int] = None
    pass_percent: Optional[Decimal] = None
    percent_decimals: Optional[int] = None
    rounding_mode: Optional[str] = Field(default=None, pattern="^(HALF_UP|HALF_EVEN|UP|DOWN)$")
    rank_scope: Optional[str] = Field(default=None, pattern="^(SECTION|STANDARD)$")
    rank_basis: Optional[str] = Field(default=None, pattern="^(PERCENT|TOTAL)$")
    rank_include_failed: Optional[bool] = None
    missing_source_policy: Optional[str] = Field(
        default=None, pattern="^(USE_AVAILABLE|TREAT_AS_ZERO|BLOCK)$"
    )
    change_note: Optional[str] = None


class ResultSchemeSummaryResponse(BaseModel):
    id: int
    class_name: str
    academic_year: str
    version: int
    name: Optional[str] = None
    status: str
    overall_scale_id: Optional[int] = None
    pass_percent: Decimal
    percent_decimals: int
    rounding_mode: str
    rank_scope: str
    rank_basis: str
    rank_include_failed: bool
    missing_source_policy: str
    change_note: Optional[str] = None
    created_by: Optional[int] = None
    created_at: datetime
    activated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ResultSchemeDetailResponse(ResultSchemeSummaryResponse):
    overall_scale: Optional[GradingScaleResponse] = None
    exams: List[SchemeExamResponse] = Field(default_factory=list)
    subjects: List[SchemeSubjectResponse] = Field(default_factory=list)
    groups: List[SchemeSubjectGroupResponse] = Field(default_factory=list)


class SchemeCopyRequest(BaseModel):
    target_class_name: Optional[str] = Field(default=None, max_length=50)
    target_academic_year: Optional[str] = Field(default=None, max_length=9)
    name: Optional[str] = Field(default=None, max_length=150)
    change_note: Optional[str] = None


class SchemeExamsReplaceRequest(BaseModel):
    exams: List[SchemeExamInput]


class SchemeSubjectsReplaceRequest(BaseModel):
    subjects: List[SchemeSubjectInput]


class SchemeComponentWithExamInput(SchemeComponentInput):
    exam_type_id: int


class SchemeComponentsReplaceRequest(BaseModel):
    components: List[SchemeComponentWithExamInput]


class CopyExamComponentsRequest(BaseModel):
    source_exam_type_id: int
    target_exam_type_id: int
    overwrite: bool = False


class BulkAddComponentRequest(BaseModel):
    exam_type_ids: List[int] = Field(..., min_length=1)
    subject_ids: List[int] = Field(..., min_length=1)
    code: str = Field(..., max_length=30)
    display_label: str = Field(..., max_length=80)
    max_marks: Decimal = Field(..., gt=0)
    counted_max: Optional[Decimal] = None
    pass_min: Optional[Decimal] = None
    include_in_total: bool = True
    include_in_pass: bool = True
    is_required: bool = True
    display_order: int = 0


class SchemeValidationResponse(BaseModel):
    valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class StandardSubjectResponse(BaseModel):
    subject_id: int
    subject_name: str
    code: str
    divisions: List[str] = Field(default_factory=list)


class FinalResultConfigRequest(BaseModel):
    mode: str = Field(..., pattern="^(SEMESTER_2_ONLY|AVERAGE_SEM_1_2|OTHER)$")
    missing_source_policy: Optional[str] = Field(
        default=None, pattern="^(USE_AVAILABLE|TREAT_AS_ZERO|BLOCK)$"
    )
    final_exam_type_id: Optional[int] = None
    method: Optional[str] = None
    normalize_to: Optional[Decimal] = None
    best_of_n: Optional[int] = None
    subject_round_decimals: Optional[int] = None
    subject_round_mode: Optional[str] = None
    sources: List[SchemeExamSourceInput] = Field(default_factory=list)


class TestCalculatePartInput(BaseModel):
    marks_obtained: Optional[Decimal] = None
    mark_status: str = Field(
        default="ENTERED", pattern="^(ENTERED|ABSENT|EXEMPT|NOT_ENTERED)$"
    )


class TestCalculateRequest(BaseModel):
    exam_type_id: int
    # Map: exam_type_id (or current exam_type_id) -> subject_id -> component_code -> part input
    marks: Dict[int, Dict[int, Dict[str, TestCalculatePartInput]]] = Field(default_factory=dict)


class StudentSubjectEnrollmentInput(BaseModel):
    student_id: int
    academic_year: str = Field(..., max_length=9)
    subject_id: int
    slot_code: Optional[str] = Field(default=None, max_length=30)


class StudentSubjectEnrollmentResponse(StudentSubjectEnrollmentInput):
    id: int

    model_config = {"from_attributes": True}


class AcademicYearsResponse(BaseModel):
    current_year: str
    years: List[str] = Field(default_factory=list)


class RolloverRequest(BaseModel):
    from_year: str = Field(..., min_length=4, max_length=9)
    to_year: str = Field(..., min_length=4, max_length=9)


class RolloverCreatedItem(BaseModel):
    class_name: str
    source_scheme_id: int
    new_scheme_id: int
    version: int


class RolloverSkippedItem(BaseModel):
    class_name: str
    source_scheme_id: Optional[int] = None
    reason: str


class RolloverResponse(BaseModel):
    from_year: str
    to_year: str
    created: List[RolloverCreatedItem] = Field(default_factory=list)
    skipped: List[RolloverSkippedItem] = Field(default_factory=list)
