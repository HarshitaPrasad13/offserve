import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.features.keys.models import ApiKey
from controlplane.features.teams.models import Team


@dataclass(frozen=True)
class TeamSummary:
    team: Team
    active_keys: int


async def create_team(
    session: AsyncSession, name: str, *, burst: int, refill_per_second: float
) -> bool:
    """Create the team. Returns False if a team with this name already exists.

    ON CONFLICT DO NOTHING makes two concurrent creates of the same name safe: one wins,
    the other gets False.
    """
    inserted = await session.execute(
        insert(Team)
        .values(
            id=uuid.uuid4(),
            name=name,
            rate_limit_burst=burst,
            rate_limit_per_second=refill_per_second,
        )
        .on_conflict_do_nothing(index_elements=[Team.name])
        .returning(Team.id)
    )
    created = inserted.scalar_one_or_none() is not None
    # Only a real change is saved (with its audit entry); a duplicate changes nothing.
    await (session.commit() if created else session.rollback())
    return created


async def get_team(session: AsyncSession, name: str) -> Team | None:
    return (await session.execute(select(Team).where(Team.name == name))).scalar_one_or_none()


def _summaries() -> Select:
    active_keys = func.count(ApiKey.id).filter(ApiKey.revoked_at.is_(None))
    return (
        select(Team, active_keys)
        .outerjoin(ApiKey, ApiKey.team_id == Team.id)
        .group_by(Team.id)
        # Teams updated with a bulk UPDATE in this session must be re-read, not taken from memory.
        .execution_options(populate_existing=True)
    )


async def list_teams(session: AsyncSession) -> list[TeamSummary]:
    rows = await session.execute(_summaries().order_by(Team.name))
    return [TeamSummary(team=team, active_keys=count) for team, count in rows]


async def get_team_summary(session: AsyncSession, name: str) -> TeamSummary | None:
    row = (await session.execute(_summaries().where(Team.name == name))).one_or_none()
    return TeamSummary(team=row[0], active_keys=row[1]) if row else None


async def update_limits(
    session: AsyncSession,
    name: str,
    *,
    burst: int | None,
    refill_per_second: float | None,
) -> bool:
    """Change the limits that are not None. Returns False if the team does not exist."""
    values: dict[str, int | float] = {}
    if burst is not None:
        values["rate_limit_burst"] = burst
    if refill_per_second is not None:
        values["rate_limit_per_second"] = refill_per_second
    result = await session.execute(update(Team).where(Team.name == name).values(**values))
    updated = result.rowcount == 1
    await (session.commit() if updated else session.rollback())
    return updated
