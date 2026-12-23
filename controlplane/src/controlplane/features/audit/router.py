from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.audit import AuditLog, verify
from controlplane.core.db import get_session
from controlplane.features.audit.schemas import AuditItem, AuditList, VerifyResult

# Read only: there is no way to change or delete an entry through the API.
router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("")
async def list_entries(
    user: str | None = None,
    action: str | None = None,
    since: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 50,
    session: AsyncSession = Depends(get_session),
) -> AuditList:
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if user is not None:
        query = query.where(AuditLog.username == user)
    if action is not None:
        query = query.where(AuditLog.action == action)
    if since is not None:
        query = query.where(AuditLog.at >= since)
    rows = (await session.execute(query)).scalars()
    return AuditList(data=[AuditItem.of(row) for row in rows])


@router.get("/verify", response_model=VerifyResult, response_model_exclude_none=True)
async def verify_chain(session: AsyncSession = Depends(get_session)) -> VerifyResult:
    entries, last_hash, broken = await verify(session)
    if broken is None:
        return VerifyResult(intact=True, entries=entries, last_hash=last_hash)
    return VerifyResult(
        intact=False, entries=entries, broken_at=broken.entry_id, broken_at_time=broken.at
    )
