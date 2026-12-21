from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.features.teams import service
from controlplane.features.teams.schemas import (
    TEAM_NAME_PATTERN,
    CreateTeamRequest,
    TeamItem,
    TeamList,
    UpdateTeamRequest,
)

router = APIRouter(prefix="/teams", tags=["teams"])

TeamNamePath = Annotated[str, Path(pattern=TEAM_NAME_PATTERN)]


def _item(summary: service.TeamSummary) -> TeamItem:
    team = summary.team
    return TeamItem(
        name=team.name,
        burst=team.rate_limit_burst,
        refill_per_second=team.rate_limit_per_second,
        active_keys=summary.active_keys,
        created_at=team.created_at,
    )


async def _team_or_404(session: AsyncSession, name: str) -> TeamItem:
    summary = await service.get_team_summary(session, name)
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"team '{name}' does not exist"
        )
    return _item(summary)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_team(
    body: CreateTeamRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> TeamItem:
    settings = request.app.state.settings
    created = await service.create_team(
        session,
        body.name,
        burst=body.burst if body.burst is not None else settings.default_burst,
        refill_per_second=(
            body.refill_per_second
            if body.refill_per_second is not None
            else settings.default_refill_per_second
        ),
    )
    if not created:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"team '{body.name}' already exists"
        )
    return await _team_or_404(session, body.name)


@router.get("")
async def list_teams(session: AsyncSession = Depends(get_session)) -> TeamList:
    return TeamList(data=[_item(s) for s in await service.list_teams(session)])


@router.patch("/{name}")
async def update_team(
    name: TeamNamePath, body: UpdateTeamRequest, session: AsyncSession = Depends(get_session)
) -> TeamItem:
    updated = await service.update_limits(
        session, name, burst=body.burst, refill_per_second=body.refill_per_second
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"team '{name}' does not exist"
        )
    return await _team_or_404(session, name)
