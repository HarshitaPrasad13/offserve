from datetime import datetime

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.features.rollouts import service
from controlplane.features.rollouts.schemas import (
    RollbackResult,
    RolloutItem,
    RolloutList,
    StartRolloutRequest,
)

router = APIRouter(prefix="/rollouts", tags=["rollouts"])


def _now(request: Request) -> datetime:
    return request.app.state.clock()


@router.post("", status_code=status.HTTP_201_CREATED)
async def start_rollout(
    body: StartRolloutRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> RolloutItem:
    rollout = await service.start(
        session,
        request.app.state.settings.models_dir,
        request.app.state.deploy_limits,
        body.name,
        body.version,
        service.RolloutPlan(
            canary=body.canary,
            then=body.then,
            step_seconds=body.step_seconds,
            dataset=body.dataset,
            min_requests=body.min_requests,
            speed_check=body.speed_check,
        ),
        _now(request),
        service.GateSettings(
            evals_dir=request.app.state.settings.evals_dir,
            margin=request.app.state.settings.eval_gate_margin,
        ),
    )
    return RolloutItem.of(rollout)


@router.get("")
async def list_rollouts(
    model: str | None = None, session: AsyncSession = Depends(get_session)
) -> RolloutList:
    return RolloutList(
        data=[RolloutItem.of(r) for r in await service.latest_per_model(session, model)]
    )


@router.post("/{name}/rollback")
async def rollback(
    name: str, request: Request, session: AsyncSession = Depends(get_session)
) -> RollbackResult:
    result = await service.rollback(
        session,
        request.app.state.settings.models_dir,
        request.app.state.deploy_limits,
        name,
        _now(request),
    )
    return RollbackResult(outcome=result.outcome, rollout=RolloutItem.of(result.rollout))
