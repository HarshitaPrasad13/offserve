"""Starting, rolling back and listing rollouts (Phase 4 step 4). The steps in between are
taken by the rollout controller, on the deployment loop's pass."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.engines import Engine, FakeEngineOff
from controlplane.core.names import model_ref
from controlplane.features.deployments import service as deployments
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import State
from controlplane.features.evals import dataset as datasets
from controlplane.features.evals.models import EvalRun
from controlplane.features.registry import service as registry
from controlplane.features.registry.errors import VersionNotRegistered
from controlplane.features.registry.models import Model, ModelVersion
from controlplane.features.rollouts import errors
from controlplane.features.rollouts.models import ACTIVE, Rollout, RolloutState
from controlplane.features.traffic import service as traffic


@dataclass(frozen=True)
class RolloutPlan:
    canary: int
    then: int
    step_seconds: int
    # The golden dataset, like "general:1"; None means the newest "general" (step 5 rule 2).
    dataset: str | None = None
    min_requests: int = 20
    speed_check: bool = True


@dataclass(frozen=True)
class GateSettings:
    evals_dir: str
    margin: float


@dataclass(frozen=True)
class RollbackOutcome:
    # "started", "already_rolling_back" or "already_rolled_back" (edge case 2).
    outcome: str
    rollout: Rollout


async def start(
    session: AsyncSession,
    models_dir: str,
    limits: deployments.DeployLimits,
    name: str,
    version: str,
    plan: RolloutPlan,
    now: datetime,
    gate: GateSettings,
) -> Rollout:
    """Check the request, deploy the new version and store the rollout (step 4 rules 1 to 5;
    step 5 rules 2 to 5 and 24)."""
    new = await registry.get_version(session, name, version)
    if new.format == Engine.FAKE.value and not limits.allow_fake_engine:
        raise FakeEngineOff()
    active = await _active(session, new.model_id)
    if active is not None:
        raise errors.AlreadyInProgress(name, active.state)

    ready = await _ready_versions(session, new.model_id)
    others = [v for v in ready if v.id != new.id]
    if not others and len(ready) == 1:
        raise errors.AlreadyServing(name, version)
    if not others:
        raise errors.NoReadyVersion(name)
    if len(others) > 1:
        raise errors.MoreThanOneReady(name, [v.version for v in others])
    [old] = others
    dataset = datasets.load(gate.evals_dir, plan.dataset)
    old_run = await _latest_finished_score(session, old.id, dataset.name, dataset.version)
    if old_run is None:
        raise errors.NoBaseline(model_ref(name, old.version), dataset.name, dataset.version)

    # The usual deploy, with its memory fit check; if it is refused, nothing is stored.
    await deployments.deploy(
        session,
        models_dir,
        limits,
        deployments.DeployRequest(name, version, None, None),
        now,
        commit=False,
    )
    rollout = Rollout(
        model_id=new.model_id,
        old_version_id=old.id,
        new_version_id=new.id,
        old_version=old.version,
        new_version=new.version,
        canary_percent=plan.canary,
        then_percent=plan.then,
        step_seconds=plan.step_seconds,
        state=RolloutState.PENDING.value,
        traffic_percent=0,
        started_at=now,
        dataset=dataset.name,
        dataset_version=dataset.version,
        old_score=old_run.score,
        pass_mark=round(old_run.score - gate.margin, 1),
        min_requests=plan.min_requests,
        speed_check=plan.speed_check,
    )
    session.add(rollout)
    await session.commit()
    return await _get(session, rollout.id)


async def rollback(
    session: AsyncSession,
    models_dir: str,
    limits: deployments.DeployLimits,
    name: str,
    now: datetime,
) -> RollbackOutcome:
    """Go back to the old version (rules 10 and 11, question 1, edge cases 1 and 2)."""
    rollout = await _latest(session, name, for_update=True)
    if rollout is None:
        raise errors.NothingToRollBack(name)
    state = RolloutState(rollout.state)
    if state is RolloutState.FINISHING:
        raise errors.Finishing(name)
    if state is RolloutState.ROLLING_BACK:
        return RollbackOutcome("already_rolling_back", rollout)
    if state is RolloutState.ROLLED_BACK:
        return RollbackOutcome("already_rolled_back", rollout)

    if state is RolloutState.COMPLETE:
        # The old version was stopped: deploy it again first; the controller moves the
        # traffic once it is ready.
        if rollout.old_version_id is None:
            raise VersionNotRegistered(name, rollout.old_version)
        await deployments.deploy(
            session,
            models_dir,
            limits,
            deployments.DeployRequest(name, rollout.old_version, None, None),
            now,
            commit=False,
        )
        rollout = await _get(session, rollout.id, for_update=True)
        rollout.after_completion = True
        rollout.reason = "rolled back by hand after completion"
    else:
        await move_traffic_to_old(session, rollout, now)
        rollout.reason = "rolled back by hand"
        await deployments.undeploy(session, name, rollout.new_version, now, commit=False)
    rollout.state = RolloutState.ROLLING_BACK.value
    rollout.finished_at = None
    await session.commit()
    return RollbackOutcome("started", await _get(session, rollout.id))


async def move_traffic_to_old(session: AsyncSession, rollout: Rollout, now: datetime) -> None:
    """All chats to the old version at once: the new one gets 0%. The caller commits."""
    if rollout.new_version_id is not None and rollout.old_version_id is not None:
        await traffic.write_split(
            session, rollout.model_id, rollout.new_version_id, 0, rollout.old_version_id, now
        )
    rollout.traffic_percent = 0


async def latest_per_model(session: AsyncSession, name: str | None) -> list[Rollout]:
    """The newest rollout of each model name, by name (rule 12)."""
    query = (
        select(Rollout)
        .join(Model, Model.id == Rollout.model_id)
        .ext(distinct_on(Rollout.model_id))
        .order_by(Rollout.model_id, Rollout.started_at.desc())
        .execution_options(populate_existing=True)
    )
    if name is not None:
        query = query.where(Model.name == name)
    found = list(await session.scalars(query))
    return sorted(found, key=lambda r: r.name)


async def active_rollout_ids(session: AsyncSession) -> list:
    return list(
        await session.scalars(
            select(Rollout.id).where(Rollout.state.in_([s.value for s in ACTIVE]))
        )
    )


async def _active(session: AsyncSession, model_id) -> Rollout | None:
    return await session.scalar(
        select(Rollout).where(
            Rollout.model_id == model_id, Rollout.state.in_([s.value for s in ACTIVE])
        )
    )


async def _latest(session: AsyncSession, name: str, *, for_update: bool = False):
    query = (
        select(Rollout)
        .join(Model, Model.id == Rollout.model_id)
        .where(Model.name == name)
        .order_by(Rollout.started_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if for_update:
        query = query.with_for_update(of=Rollout)
    return await session.scalar(query)


async def _get(session: AsyncSession, rollout_id, *, for_update: bool = False) -> Rollout:
    query = (
        select(Rollout).where(Rollout.id == rollout_id).execution_options(populate_existing=True)
    )
    if for_update:
        query = query.with_for_update(of=Rollout)
    return (await session.scalars(query)).one()


async def _latest_finished_score(
    session: AsyncSession, version_id, dataset: str, dataset_version: int
) -> EvalRun | None:
    """The old version's newest finished score on this dataset version (step 5 rule 3)."""
    return await session.scalar(
        select(EvalRun)
        .where(
            EvalRun.model_version_id == version_id,
            EvalRun.dataset == dataset,
            EvalRun.dataset_version == dataset_version,
            EvalRun.state == "finished",
        )
        .order_by(EvalRun.started_at.desc())
        .limit(1)
    )


async def _ready_versions(session: AsyncSession, model_id) -> list[ModelVersion]:
    result = await session.scalars(
        select(ModelVersion)
        .join(Deployment, Deployment.model_version_id == ModelVersion.id)
        .where(ModelVersion.model_id == model_id, Deployment.state == State.READY.value)
        .order_by(ModelVersion.created_at)
    )
    return list(result)
