from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field

from app.core.modules import ModuleKey


class DelegationAssignRequest(BaseModel):
    teacher_id: int
    note: Optional[str] = Field(None, max_length=255)


class DelegationHolderInfo(BaseModel):
    id: int
    name: str
    teacher_id: Optional[str] = None
    assigned_at: datetime
    note: Optional[str] = None


class ModuleDelegationResponse(BaseModel):
    module_key: ModuleKey
    holder: Optional[DelegationHolderInfo] = None


class DelegationHistoryItem(BaseModel):
    id: int
    module_key: str
    teacher_id: int
    teacher_name: Optional[str] = None
    teacher_code: Optional[str] = None
    assigned_by_id: int
    assigned_by_name: Optional[str] = None
    assigned_at: datetime
    revoked_at: Optional[datetime] = None
    revoked_by_id: Optional[int] = None
    revoked_by_name: Optional[str] = None
    note: Optional[str] = None


class DelegationHistoryResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[DelegationHistoryItem]
