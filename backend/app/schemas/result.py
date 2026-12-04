from pydantic import BaseModel, Field
from typing import Optional, List
from app.schemas.result_component import ResultComponentEntry

# Per-component marks must be non-negative; upper bound enforced by service against DB max.
MIN_MARKS = 0

class MarkEntry(BaseModel):
    student_id: int
    subject_id: int
    exam_type_id: int

class ResultSubmitRequest(BaseModel):
    class_id: int
    exam_type_id: int
    marks: List[MarkEntry]

class TeacherMarkEntry(BaseModel):
    student_id: int
    subject_id: int
    exam_type_id: int

class TeacherResultSubmit(BaseModel):
    class_id: int
    exam_type_id: int
    marks: List[TeacherMarkEntry]

class ResultResponse(BaseModel):
    id: int
    student_id: int
    student_roll_no: Optional[str] = None
    student_name: Optional[str] = None
    student_class: Optional[str] = None
    student_division: Optional[str] = None

    subject_id: int
    subject_name: Optional[str] = None
    subject_code: Optional[str] = None

    exam_type_id: int
    exam_type_name: Optional[str] = None

    marks_obtained: float
    total_marks: float
    percentage: Optional[float] = None
    grade: Optional[str] = None
    status: str
    submitted_by_id: int
    approved_by_id: Optional[int] = None

    class Config:
        from_attributes = True

class ResultCreate(BaseModel):
    student_id: int
    subject_id: int
    exam_type_id: int
    percentage: Optional[float] = None
    grade: Optional[str] = None
    submitted_by_id: Optional[int] = None

class ResultBatchCreate(BaseModel):
    results: List[ResultCreate]

class ResultUpdate(BaseModel):
    marks_obtained: Optional[float] = None
    total_marks: Optional[float] = None
    status: Optional[str] = None
    components: Optional[List[ResultComponentEntry]] = None

class ResultApproval(BaseModel):
    status: Optional[str] = None
    approved: Optional[bool] = None

class ResultCreateWithComponents(BaseModel):
    student_id: int
    subject_id: int
    exam_type_id: int
    components: List[ResultComponentEntry]
    submitted_by_id: Optional[int] = None

class ResultBatchCreateWithComponents(BaseModel):
    results: List[ResultCreateWithComponents]
