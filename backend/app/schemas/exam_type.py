from typing import Optional
from pydantic import BaseModel, Field

class ExamTypeCreate(BaseModel):
    name: str = Field(..., max_length=50)
    weightage: float = Field(default=1.0, ge=0.0, le=1.0)
    category: Optional[str] = Field(default=None, pattern="^(UNIT|SEMESTER)$")

class ExamTypeUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=50)
    weightage: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    category: Optional[str] = Field(default=None, pattern="^(UNIT|SEMESTER)$")

class ExamTypeResponse(BaseModel):
    id: int
    name: str
    weightage: float
    category: str = "UNIT"

    class Config:
        from_attributes = True
