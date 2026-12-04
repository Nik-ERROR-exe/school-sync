from __future__ import annotations

from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field


class GradeBandInput(BaseModel):
    grade: str = Field(..., max_length=10)
    min_value: Decimal
    remark: Optional[str] = Field(default=None, max_length=100)
    grade_point: Optional[Decimal] = None
    is_fail: bool = False
    sort_order: int = 0


class GradeBandResponse(GradeBandInput):
    id: int
    scale_id: int

    model_config = {"from_attributes": True}


class GradingScaleCreate(BaseModel):
    name: str = Field(..., max_length=100)
    basis: str = Field(default="PERCENT", pattern="^(PERCENT|MARKS)$")
    bands: List[GradeBandInput] = Field(default_factory=list)


class GradingScaleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=100)
    basis: Optional[str] = Field(default=None, pattern="^(PERCENT|MARKS)$")
    bands: Optional[List[GradeBandInput]] = None


class GradingScaleResponse(BaseModel):
    id: int
    name: str
    basis: str
    bands: List[GradeBandResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}
