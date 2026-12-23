from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.features.deployments import service
from controlplane.features.deployments.schemas import (
    DeploymentDetail,
    DeploymentItem,
    DeploymentList,
    DeployRequestBody,
    DeployResult,
    LogsResult,
    RouteItem,
    RouteList,
    UndeployResult,
)
from controlplane.features.traffic.service import refuse_during_rollout

router = APIRouter(prefix="/deployments", tags=["deployments"])
# Read by the gateway on the internal network; it holds only model names and addresses.
internal_router = APIRouter(prefix="/internal", tags=["internal"])

DEPLOYMENT_PATH = "/{name}/{version}"
DEFAULT_LOG_LINES = 100
MAX_LOG_LINES = 10_000


def _now(request: Request) -> datetime:
    return request.app.state.clock()


@router.post("", status_code=status.HTTP_201_CREATED)
async def deploy(
    body: DeployRequestBody,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> DeployResult:
    settings = request.app.state.settings
    outcome = await service.deploy(
        session,
        settings.models_dir,
        request.app.state.deploy_limits,
        service.DeployRequest(
            name=body.name,
            version=body.version,
            max_model_len=body.max_model_len,
            gpu_share=body.gpu_share,
        ),
        _now(request),
    )
    response.status_code = status.HTTP_201_CREATED if outcome.created else status.HTTP_200_OK
    return DeployResult(created=outcome.created, deployment=DeploymentItem.of(outcome.deployment))


@router.get("")
async def list_deployments(session: AsyncSession = Depends(get_session)) -> DeploymentList:
    splits = await service.traffic_splits(session)
    return DeploymentList(
        data=[
            DeploymentItem.of(d, (splits.get(d.version.name) or {}).get(d.version.version))
            for d in await service.list_deployments(session)
        ]
    )


@router.get(DEPLOYMENT_PATH)
async def show_deployment(
    name: str, version: str, session: AsyncSession = Depends(get_session)
) -> DeploymentDetail:
    return DeploymentDetail.of(await service.get_deployment(session, name, version))


@router.post(DEPLOYMENT_PATH + "/undeploy")
async def undeploy(
    name: str, version: str, request: Request, session: AsyncSession = Depends(get_session)
) -> UndeployResult:
    # A rollout's two versions are stopped by the rollout itself (rollout rule 13).
    await refuse_during_rollout(session, name, version)
    outcome = await service.undeploy(session, name, version, _now(request))
    return UndeployResult(
        already_stopped=outcome.already_stopped,
        deployment=DeploymentItem.of(outcome.deployment),
        drain_timeout_seconds=request.app.state.settings.drain_timeout_seconds,
    )


@router.get(DEPLOYMENT_PATH + "/logs")
async def logs(
    name: str,
    version: str,
    request: Request,
    tail: Annotated[int, Query(ge=1, le=MAX_LOG_LINES)] = DEFAULT_LOG_LINES,
    session: AsyncSession = Depends(get_session),
) -> LogsResult:
    found = await service.read_logs(session, request.app.state.driver, name, version, tail)
    return LogsResult(lines=found.text, saved=found.saved, state=found.state)


@internal_router.get("/routes")
async def routes(session: AsyncSession = Depends(get_session)) -> RouteList:
    return RouteList(data=[RouteItem.of(r) for r in await service.routes(session)])
