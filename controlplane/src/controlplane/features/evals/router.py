import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.features.evals import errors, service
from controlplane.features.evals.schemas import EvalRunDetail, EvalRunItem, StartEvalRequest

router = APIRouter(prefix="/evals", tags=["evals"])


def _now(request: Request) -> datetime:
    return request.app.state.clock()


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_eval(
    body: StartEvalRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> EvalRunItem:
    started = await service.start_run(
        session,
        request.app.state.settings.evals_dir,
        body.name,
        body.version,
        body.dataset,
        _now(request),
        allow_fake_engine=request.app.state.settings.allow_fake_engine,
    )
    request.app.state.evals.start(started.run.id, started.dataset.cases)
    return EvalRunItem.of(started.run)


@router.get("/runs/{run_id}")
async def show_run(run_id: str, session: AsyncSession = Depends(get_session)) -> EvalRunDetail:
    try:
        parsed = uuid.UUID(run_id)
    except ValueError:
        raise errors.RunNotFound(run_id) from None
    return EvalRunDetail.of(await service.get_run(session, parsed))


@router.get("/{name}/{version}/latest")
async def latest(
    name: str, version: str, session: AsyncSession = Depends(get_session)
) -> EvalRunDetail:
    return EvalRunDetail.of(await service.latest_run(session, name, version))
