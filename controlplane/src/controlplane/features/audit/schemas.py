from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel

from controlplane.core.audit import AuditLog


class AuditItem(BaseModel):
    id: int
    at: datetime
    username: str
    role: str
    action: str
    target: str
    result: str
    status: int | None
    details: dict[str, Any]

    @classmethod
    def of(cls, row: AuditLog) -> Self:
        return cls(
            id=row.id,
            at=row.at,
            username=row.username,
            role=row.role,
            action=row.action,
            target=row.target,
            result=row.result,
            status=row.status,
            details=row.details,
        )


class AuditList(BaseModel):
    data: list[AuditItem]


class VerifyResult(BaseModel):
    intact: bool
    entries: int
    last_hash: str | None = None
    broken_at: int | None = None
    broken_at_time: datetime | None = None
