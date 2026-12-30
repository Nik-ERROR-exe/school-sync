from typing import List, Optional
from pydantic import BaseModel, Field

class ResultComponentEntry(BaseModel):
    component_code: str
    marks_obtained: Optional[float] = Field(default=None, ge=0)
    mark_status: str = Field(
        default="ENTERED",
        pattern="^(ENTERED|ABSENT|EXEMPT|NOT_ENTERED)$",
    )

class ResultComponentResponse(ResultComponentEntry):
    id: int
    model_config = {"from_attributes": True}


class ResultCellPatchRequest(BaseModel):
    student_id: int
    subject_id: int
    exam_type_id: int
    component_code: str = Field(..., min_length=1, max_length=30)
    marks_obtained: Optional[float] = Field(default=None, ge=0)
    mark_status: Optional[str] = Field(
        default="ENTERED",
        pattern="^(ENTERED|ABSENT|EXEMPT|NOT_ENTERED)$",
    )
    academic_year: Optional[str] = Field(default=None, max_length=9)


class ResultCellComponentOut(BaseModel):
    component_code: str
    marks_obtained: Optional[float] = None
    mark_status: str = "ENTERED"


class ResultCellGroupOut(BaseModel):
    group_id: int
    code: str
    name_en: str
    name_mr: Optional[str] = None
    marks_obtained: Optional[float] = None
    total_marks: Optional[float] = None
    percentage: Optional[float] = None
    grade: Optional[str] = None
    status: Optional[str] = None


class ResultCellSubjectResponse(BaseModel):
    student_id: int
    subject_id: int
    subject_name: str
    components: List[ResultCellComponentOut]
    marks_obtained: Optional[float] = None
    total_marks: Optional[float] = None
    percentage: Optional[float] = None
    grade: Optional[str] = None
    status: Optional[str] = None
    result_id: Optional[int] = None
    group_result: Optional[ResultCellGroupOut] = None
