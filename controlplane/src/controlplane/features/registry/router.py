from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.core.security import CurrentUser, require_permission
from controlplane.features.deployments import service as deployments
from controlplane.features.deployments.states import State
from controlplane.features.evals import service as evals
from controlplane.features.evals.schemas import EvalScore
from controlplane.features.registry import service
from controlplane.features.registry.errors import VersionInUse
from controlplane.features.registry.schemas import (
    ModelVersionDetail,
    ModelVersionItem,
    ModelVersionList,
    RegisterModelRequest,
    VerifyResult,
)

router = APIRouter(prefix="/models", tags=["models"])

VERSION_PATH = "/{name}/versions/{version}"


def _models_dir(request: Request) -> str:
    return request.app.state.settings.models_dir


async def _detail(session: AsyncSession, found) -> ModelVersionDetail:
    return ModelVersionDetail.of_version(
        found,
        await deployments.state_of_version(session, found.id),
        EvalScore.of(await evals.latest_finished_run(session, found.id)),
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def register_model(
    body: RegisterModelRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> ModelVersionDetail:
    found = await service.register_version(
        session,
        _models_dir(request),
        service.NewVersion(
            path=body.path,
            name=body.name,
            version=body.version,
            license=body.license,
            description=body.description,
            added_by=current.username,
            allow_fake_engine=request.app.state.settings.allow_fake_engine,
        ),
    )
    return await _detail(session, found)


@router.get("")
async def list_models(session: AsyncSession = Depends(get_session)) -> ModelVersionList:
    return ModelVersionList(
        data=[ModelVersionItem.of(v) for v in await service.list_versions(session)]
    )


@router.get(VERSION_PATH)
async def show_model(
    name: str, version: str, session: AsyncSession = Depends(get_session)
) -> ModelVersionDetail:
    return await _detail(session, await service.get_version(session, name, version))


@router.post(VERSION_PATH + "/verify")
async def verify_model(
    name: str, version: str, request: Request, session: AsyncSession = Depends(get_session)
) -> VerifyResult:
    problems = await service.verify_version(session, _models_dir(request), name, version)
    return VerifyResult.of(problems)


@router.delete(VERSION_PATH)
async def delete_model(
    name: str, version: str, session: AsyncSession = Depends(get_session)
) -> ModelVersionItem:
    found = await service.get_version(session, name, version)
    state = await deployments.state_of_version(session, found.id)
    if state is not None and state != State.STOPPED.value:
        raise VersionInUse(name, version, state)
    return ModelVersionItem.of(await service.delete_version(session, name, version))
