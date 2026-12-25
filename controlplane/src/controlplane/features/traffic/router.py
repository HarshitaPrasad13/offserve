from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.features.traffic import service
from controlplane.features.traffic.schemas import ClearResult, SetSplitRequest, SplitResult

router = APIRouter(prefix="/traffic", tags=["traffic"])


def _now(request: Request) -> datetime:
    return request.app.state.clock()


@router.put("/{name}")
async def set_split(
    name: str, body: SetSplitRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> SplitResult:
    shares = await service.set_split(
        session, name, body.version, body.percent, body.rest, _now(request)
    )
    return SplitResult.of(name, shares)


@router.get("/{name}")
async def show_split(name: str, session: AsyncSession = Depends(get_session)) -> SplitResult:
    return SplitResult.of(name, await service.get_split(session, name))


@router.delete("/{name}")
async def clear_split(name: str, session: AsyncSession = Depends(get_session)) -> ClearResult:
    return ClearResult(model=name, removed=await service.clear_split(session, name))
