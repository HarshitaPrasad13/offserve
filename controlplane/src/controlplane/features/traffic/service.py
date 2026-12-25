"""Traffic splits: which share of a model name's chats each of two versions gets (Phase 4
step 3). The control plane only stores the split; the gateway picks a version for each chat."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.names import model_ref
from controlplane.features.deployments import service as deployments
from controlplane.features.deployments.states import State
from controlplane.features.registry import service as registry
from controlplane.features.registry.models import Model
from controlplane.features.rollouts.errors import InProgress
from controlplane.features.rollouts.models import ACTIVE, Rollout
from controlplane.features.traffic import errors
from controlplane.features.traffic.models import TrafficSplit


@dataclass(frozen=True)
class Share:
    version: str
    percent: int
    # The deployment's state, or "not deployed".
    state: str


async def set_split(
    session: AsyncSession, name: str, version: str, percent: int, rest: str, now: datetime
) -> list[Share]:
    """Send `percent` of the chats to `version` and the rest to `rest` (split rules 1 to 6)."""
    await refuse_during_rollout(session, name)
    if version == rest:
        raise errors.SameVersion()
    chosen = await registry.get_version(session, name, version)
    other = await registry.get_version(session, name, rest)
    for found in (chosen, other):
        state = await deployments.state_of_version(session, found.id)
        if state != State.READY.value:
            raise errors.NotReady(model_ref(name, found.version), state)

    await write_split(session, chosen.model_id, chosen.id, percent, other.id, now)
    await session.commit()
    return await _shares(session, await _find(session, name))


async def get_split(session: AsyncSession, name: str) -> list[Share] | None:
    """The split of a model name, or None when it has none (split rule 12)."""
    return await _shares(session, await _find(session, name))


async def clear_split(session: AsyncSession, name: str) -> bool:
    """Remove the split; False when there was none, which is not an error (split rule 13)."""
    await refuse_during_rollout(session, name)
    split = await _find(session, name)
    if split is None:
        return False
    await remove_split(session, split.model_id)
    await session.commit()
    return True


async def write_split(
    session: AsyncSession, model_id, version_id, percent: int, rest_version_id, now: datetime
) -> None:
    """Store a split without the checks, for rollouts. The caller commits."""
    split = await session.get(TrafficSplit, model_id)
    if split is None:
        split = TrafficSplit(model_id=model_id)
        session.add(split)
    split.version_id = version_id
    split.rest_version_id = rest_version_id
    split.percent = percent
    split.updated_at = now
    await session.flush()


async def remove_split(session: AsyncSession, model_id) -> None:
    """Remove a split without the checks, for rollouts. The caller commits."""
    await session.execute(delete(TrafficSplit).where(TrafficSplit.model_id == model_id))


async def refuse_during_rollout(
    session: AsyncSession, name: str, version: str | None = None
) -> None:
    """While a rollout of `name` runs, it alone changes the split and stops its two versions
    (rollout rule 13). With `version`, only that rollout's two versions are refused."""
    rollout = await session.scalar(
        select(Rollout)
        .join(Model, Model.id == Rollout.model_id)
        .where(Model.name == name, Rollout.state.in_([s.value for s in ACTIVE]))
    )
    if rollout is None:
        return
    if version is None or version in (rollout.old_version, rollout.new_version):
        raise InProgress(name)


async def _find(session: AsyncSession, name: str) -> TrafficSplit | None:
    return await session.scalar(
        select(TrafficSplit)
        .join(Model, Model.id == TrafficSplit.model_id)
        .where(Model.name == name)
        .execution_options(populate_existing=True)
    )


async def _shares(session: AsyncSession, split: TrafficSplit | None) -> list[Share] | None:
    if split is None:
        return None
    shares = []
    for version, percent in split.shares():
        state = await deployments.state_of_version(session, version.id)
        shares.append(Share(version.version, percent, state or "not deployed"))
    return shares
