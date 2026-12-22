"""Starting eval runs and reading them back. Running the cases is the runner's job."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.engines import Engine, FakeEngineOff
from controlplane.core.names import model_ref
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import State
from controlplane.features.evals import dataset as datasets
from controlplane.features.evals import errors
from controlplane.features.evals.models import EvalRun
from controlplane.features.registry import service as registry

# Sent with every case (eval rule 13) and stored with every run (eval rule 22).
TEMPERATURE = 0
DEFAULT_MAX_TOKENS = 64
CASE_TIMEOUT_SECONDS = 60
SETTINGS = {
    "temperature": TEMPERATURE,
    "max_tokens": DEFAULT_MAX_TOKENS,
    "enable_thinking": False,
    "case_timeout_seconds": CASE_TIMEOUT_SECONDS,
}
INTERRUPTED = "interrupted by a control plane restart"


@dataclass(frozen=True)
class StartedRun:
    run: EvalRun
    dataset: datasets.Dataset


async def start_run(
    session: AsyncSession,
    evals_dir: str,
    name: str,
    version: str,
    dataset_spec: str | None,
    now: datetime,
    allow_fake_engine: bool = False,
) -> StartedRun:
    found = await registry.get_version(session, name, version)
    if found.format == Engine.FAKE.value and not allow_fake_engine:
        raise FakeEngineOff()
    ref = model_ref(name, version)
    dataset = datasets.load(evals_dir, dataset_spec)
    await _check_not_changed(session, dataset)
    state = await ready_state(session, found.id)
    if state != State.READY.value:
        raise errors.NotReady(ref, state)
    await _check_none_running(session, found.id, ref)

    run = EvalRun(
        id=uuid.uuid4(),
        model_version_id=found.id,
        dataset=dataset.name,
        dataset_version=dataset.version,
        dataset_sha256=dataset.sha256,
        state="running",
        passed=0,
        done=0,
        total=len(dataset.cases),
        settings=SETTINGS,
        started_at=now,
    )
    session.add(run)
    try:
        await session.commit()
    except IntegrityError:
        # Another request started one for this version at the same moment.
        await session.rollback()
        await _check_none_running(session, found.id, ref)
        raise
    return StartedRun(await get_run(session, run.id), dataset)


async def ready_state(session: AsyncSession, version_id: uuid.UUID) -> str | None:
    """The version's deployment state, or None if it was never deployed."""
    return await session.scalar(
        select(Deployment.state)
        .where(Deployment.model_version_id == version_id)
        .execution_options(populate_existing=True)
    )


async def get_run(session: AsyncSession, run_id: uuid.UUID) -> EvalRun:
    run = await session.scalar(
        select(EvalRun).where(EvalRun.id == run_id).execution_options(populate_existing=True)
    )
    if run is None:
        raise errors.RunNotFound(str(run_id))
    return run


async def latest_run(session: AsyncSession, name: str, version: str) -> EvalRun:
    found = await registry.get_version(session, name, version)
    run = await session.scalar(
        select(EvalRun)
        .where(EvalRun.model_version_id == found.id)
        .order_by(EvalRun.started_at.desc(), EvalRun.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise errors.NoRuns(model_ref(name, version))
    return run


async def latest_finished_run(session: AsyncSession, version_id: uuid.UUID) -> EvalRun | None:
    """The version's eval score in the registry (eval rule 25)."""
    return await session.scalar(
        select(EvalRun)
        .where(EvalRun.model_version_id == version_id, EvalRun.state == "finished")
        .order_by(EvalRun.finished_at.desc())
        .limit(1)
    )


async def fail_interrupted(session: AsyncSession, now: datetime) -> None:
    """Runs left `running` by a control plane that stopped can never finish (eval rule 21)."""
    await session.execute(
        update(EvalRun)
        .where(EvalRun.state == "running")
        .values(state="failed", reason=INTERRUPTED, finished_at=now)
    )
    await session.commit()


async def _check_not_changed(session: AsyncSession, dataset: datasets.Dataset) -> None:
    stored = await session.scalar(
        select(EvalRun.dataset_sha256)
        .where(EvalRun.dataset == dataset.name, EvalRun.dataset_version == dataset.version)
        .limit(1)
    )
    if stored is not None and stored != dataset.sha256:
        raise errors.DatasetChanged(dataset.name, dataset.version)


async def _check_none_running(session: AsyncSession, version_id: uuid.UUID, ref: str) -> None:
    running = await session.scalar(
        select(EvalRun.id).where(EvalRun.model_version_id == version_id, EvalRun.state == "running")
    )
    if running is not None:
        raise errors.AlreadyRunning(ref, str(running))
