"""Deploy, undeploy and look at deployments. Starting containers is the reconciler's job:
this module only records what should run, after checking that it can."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core import audit
from controlplane.core.engines import (
    Device,
    Engine,
    FakeEngineOff,
    device_for_engine,
    engine_for_format,
)
from controlplane.core.names import model_ref
from controlplane.features.deployments import errors
from controlplane.features.deployments.fit_check import (
    MemoryNeed,
    ModelShape,
    gb_to_bytes,
    memory_need,
)
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import HOLDS_MEMORY, Desired, State, move
from controlplane.features.registry import service as registry
from controlplane.features.registry.models import Model, ModelVersion
from controlplane.features.rollouts.models import Rollout, RolloutState
from controlplane.features.traffic.models import TrafficSplit
from controlplane.runtime.driver import RuntimeDriver

# Serialises deploy decisions, so two deploys at once cannot both take the last GPU memory.
DEPLOY_LOCK_ID = 7_301_001


@dataclass(frozen=True)
class DeployLimits:
    gpu_bytes: int
    cpu_bytes: int
    gpu_share_limit: float
    default_gpu_share: float
    default_max_model_len: int
    gpu_overhead_bytes: int
    cpu_overhead_bytes: int
    # llama.cpp's prompt cache (--cache-ram), counted for every llama.cpp model on the CPU.
    llamacpp_cache_bytes: int = 0
    # Phase 4 step 5 rule 24: fake versions may be deployed only with this switch on.
    allow_fake_engine: bool = False

    @classmethod
    def from_gb(
        cls,
        *,
        gpu_memory_gb: float,
        cpu_memory_gb: float,
        gpu_share_limit: float,
        default_gpu_share: float,
        default_max_model_len: int,
        gpu_overhead_gb: float,
        cpu_overhead_gb: float,
        llamacpp_cache_ram_mb: int = 0,
        allow_fake_engine: bool = False,
    ) -> "DeployLimits":
        return cls(
            gpu_bytes=gb_to_bytes(gpu_memory_gb),
            cpu_bytes=gb_to_bytes(cpu_memory_gb),
            gpu_share_limit=gpu_share_limit,
            default_gpu_share=default_gpu_share,
            default_max_model_len=default_max_model_len,
            gpu_overhead_bytes=gb_to_bytes(gpu_overhead_gb),
            cpu_overhead_bytes=gb_to_bytes(cpu_overhead_gb),
            llamacpp_cache_bytes=llamacpp_cache_ram_mb * 1024 * 1024,
            allow_fake_engine=allow_fake_engine,
        )


@dataclass(frozen=True)
class DeployRequest:
    name: str
    version: str
    max_model_len: int | None
    gpu_share: float | None


@dataclass(frozen=True)
class DeployOutcome:
    deployment: Deployment
    created: bool


@dataclass(frozen=True)
class UndeployOutcome:
    deployment: Deployment
    already_stopped: bool


@dataclass(frozen=True)
class DeploymentLogs:
    text: str
    saved: bool
    state: str


@dataclass(frozen=True)
class ReadyCopy:
    version: str
    base_url: str


@dataclass(frozen=True)
class ModelRoute:
    model: str
    state: str
    ready: list[ReadyCopy]
    # Percent of the chats per version, or None when the name has no traffic split.
    split: dict[str, int] | None = None
    # The version that is the canary of a rollout, for the gateway's rollout numbers (step 5
    # rule 10), or None.
    canary: str | None = None


async def deploy(
    session: AsyncSession,
    models_dir: str,
    limits: DeployLimits,
    request: DeployRequest,
    now: datetime,
    *,
    commit: bool = True,
) -> DeployOutcome:
    """With commit=False the caller commits (a rollout saves its own changes with it)."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": DEPLOY_LOCK_ID})
    version = await registry.get_version(session, request.name, request.version)
    ref = model_ref(request.name, request.version)
    engine = engine_for_format(version.format)
    if engine is Engine.FAKE and not limits.allow_fake_engine:
        raise FakeEngineOff()
    device = device_for_engine(engine)
    if request.gpu_share is not None and device is not Device.GPU:
        raise errors.GpuShareNotForCpu(ref)

    existing = await _deployment_for_version(session, version.id, for_update=True)
    if existing is not None and State(existing.state) in HOLDS_MEMORY:
        _check_same_settings(existing, request, ref)
        if commit:
            audit.set_ok_status(session, 200)  # already deployed: answered with 200
            await session.commit()
        return DeployOutcome(existing, created=False)

    max_model_len = request.max_model_len or min(limits.default_max_model_len, version.max_context)
    if max_model_len > version.max_context:
        raise errors.ContextTooLong(ref, version.max_context)
    missing = registry.missing_files(models_dir, version)
    if missing:
        raise errors.FilesMissing(ref, missing)

    gpu_share = None
    if device is Device.GPU:
        gpu_share = request.gpu_share or limits.default_gpu_share
        await _check_gpu_fit(session, limits, version, ref, max_model_len, gpu_share)
    else:
        await _check_cpu_fit(session, limits, version, ref, max_model_len)

    deployment = existing or Deployment(
        model_version_id=version.id, state=State.PENDING.value, state_changed_at=now
    )
    if existing is not None:
        move(deployment, State.PENDING, now)
    _reset_for_new_start(deployment, engine, max_model_len, gpu_share)
    session.add(deployment)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return DeployOutcome(await get_deployment(session, request.name, request.version), True)


async def undeploy(
    session: AsyncSession, name: str, version: str, now: datetime, *, commit: bool = True
) -> UndeployOutcome:
    """With commit=False the caller commits."""
    deployment = await _locked_deployment(session, name, version)
    state = State(deployment.state)
    if state is State.STOPPED:
        if commit:
            await session.commit()
        return UndeployOutcome(deployment, already_stopped=True)
    deployment.desired_state = Desired.STOPPED.value
    if state is State.FAILED:
        # A failed deployment has no container left to stop.
        move(deployment, State.STOPPED, now)
    elif state is State.READY:
        # It may be answering: let its running requests finish first (drain rule 1).
        move(deployment, State.DRAINING, now)
    elif state not in (State.DRAINING, State.STOPPING):
        # Not serving yet, so nothing to wait for (drain rule 9).
        move(deployment, State.STOPPING, now)
    if commit:
        await session.commit()
    return UndeployOutcome(deployment, already_stopped=False)


async def list_deployments(session: AsyncSession) -> list[Deployment]:
    result = await session.execute(
        select(Deployment)
        .join(ModelVersion)
        .join(Model)
        .order_by(Model.name, ModelVersion.created_at)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars())


async def get_deployment(session: AsyncSession, name: str, version: str) -> Deployment:
    found = await registry.get_version(session, name, version)
    deployment = await _deployment_for_version(session, found.id)
    if deployment is None:
        raise errors.NotDeployed(model_ref(name, version))
    return deployment


async def state_of_version(session: AsyncSession, version_id) -> str | None:
    deployment = await _deployment_for_version(session, version_id)
    return deployment.state if deployment else None


async def read_logs(
    session: AsyncSession, driver: RuntimeDriver, name: str, version: str, tail: int
) -> DeploymentLogs:
    """Live logs while a container exists, otherwise the lines saved when it failed (rule 45)."""
    deployment = await get_deployment(session, name, version)
    live = await driver.logs(str(deployment.id), tail)
    if live is not None:
        return DeploymentLogs(text=live, saved=False, state=deployment.state)
    return DeploymentLogs(
        text=deployment.saved_logs or "", saved=bool(deployment.saved_logs), state=deployment.state
    )


async def routes(session: AsyncSession) -> list[ModelRoute]:
    """Every model name that is deployed, with the addresses of its ready copies (rule 50)."""
    splits = await traffic_splits(session)
    canaries = await _canaries(session)
    by_model: dict[str, list[Deployment]] = {}
    for deployment in await list_deployments(session):
        if deployment.desired_state == Desired.RUNNING.value:
            by_model.setdefault(deployment.version.name, []).append(deployment)

    result = []
    for name, deployments in by_model.items():
        ready = [
            ReadyCopy(version=d.version.version, base_url=d.base_url)
            for d in deployments
            if d.state == State.READY.value and d.base_url
        ]
        # With nothing ready, the gateway's error names the state of a copy still coming up;
        # "failed" only when every copy has failed (drain rules 15 and 16).
        coming_up = [d.state for d in deployments if d.state != State.FAILED.value]
        state = State.READY.value if ready else (coming_up or [State.FAILED.value])[0]
        result.append(
            ModelRoute(
                model=name,
                state=state,
                ready=ready,
                split=splits.get(name),
                canary=canaries.get(name),
            )
        )
    return result


async def _canaries(session: AsyncSession) -> dict[str, str]:
    """Model name -> the new version of a rollout at `canary` or `finishing`."""
    found = await session.scalars(
        select(Rollout)
        .where(Rollout.state.in_([RolloutState.CANARY.value, RolloutState.FINISHING.value]))
        .execution_options(populate_existing=True)
    )
    return {rollout.name: rollout.new_version for rollout in found}


async def traffic_splits(session: AsyncSession) -> dict[str, dict[str, int]]:
    """Every traffic split, by model name: version -> percent (split rules 7 and 14)."""
    found = await session.scalars(select(TrafficSplit).execution_options(populate_existing=True))
    return {
        split.version.name: {version.version: percent for version, percent in split.shares()}
        for split in found
    }


def _check_same_settings(existing: Deployment, request: DeployRequest, ref: str) -> None:
    """Deploying again is fine; asking for different settings is refused (rules 33 and 34)."""
    if State(existing.state) is State.STOPPING:
        raise errors.StillStopping(ref)
    if State(existing.state) is State.DRAINING:
        raise errors.StillDraining(ref)
    if request.max_model_len is not None and request.max_model_len != existing.max_model_len:
        raise errors.SettingConflict(ref, "--max-model-len", str(existing.max_model_len))
    if request.gpu_share is not None and request.gpu_share != existing.gpu_share:
        raise errors.SettingConflict(ref, "--gpu-share", f"{existing.gpu_share:g}")


def _reset_for_new_start(
    deployment: Deployment, engine: Engine, max_model_len: int, gpu_share: float | None
) -> None:
    """A new deploy starts from a clean slate: settings, crash counts and old logs (rule 35)."""
    deployment.engine = engine.value
    deployment.max_model_len = max_model_len
    deployment.gpu_share = gpu_share
    deployment.desired_state = Desired.RUNNING.value
    deployment.restart_count = 0
    deployment.consecutive_failures = 0
    deployment.failure_times = []
    deployment.next_attempt_at = None
    deployment.base_url = None
    deployment.reason = None
    deployment.saved_logs = None


def shape_of(version: ModelVersion) -> ModelShape:
    return ModelShape(
        weights_bytes=version.weights_bytes,
        num_layers=version.num_layers,
        num_kv_heads=version.num_kv_heads,
        head_dim=version.head_dim,
        kv_bytes_per_value=version.kv_bytes_per_value,
    )


async def _check_gpu_fit(
    session: AsyncSession,
    limits: DeployLimits,
    version: ModelVersion,
    ref: str,
    max_model_len: int,
    gpu_share: float,
) -> None:
    if gpu_share > limits.gpu_share_limit:
        raise errors.GpuShareTooBig(gpu_share, limits.gpu_share_limit)
    need = memory_need(shape_of(version), max_model_len, limits.gpu_overhead_bytes)
    if need.total_bytes > limits.gpu_bytes * gpu_share:
        raise errors.DoesNotFitGpuShare(ref, need, limits.gpu_bytes, gpu_share)
    others = [
        (_ref_of(d), d.gpu_share or 0.0)
        for d in await _deployments_holding_memory(session, Device.GPU, version.id)
    ]
    if sum(share for _, share in others) + gpu_share > limits.gpu_share_limit + 1e-9:
        raise errors.GpuFull(others, limits.gpu_share_limit)


async def _check_cpu_fit(
    session: AsyncSession,
    limits: DeployLimits,
    version: ModelVersion,
    ref: str,
    max_model_len: int,
) -> None:
    need = memory_need(
        shape_of(version),
        max_model_len,
        _cpu_overhead(version, limits),
        _prompt_cache(version, limits),
    )
    others = [
        (_ref_of(d), _cpu_need(d, limits).total_bytes)
        for d in await _deployments_holding_memory(session, Device.CPU, version.id)
    ]
    if need.total_bytes + sum(used for _, used in others) > limits.cpu_bytes:
        raise errors.DoesNotFitCpu(ref, need, limits.cpu_bytes, others)


def _cpu_need(deployment: Deployment, limits: DeployLimits) -> MemoryNeed:
    return memory_need(
        shape_of(deployment.version),
        deployment.max_model_len,
        _cpu_overhead(deployment.version, limits),
        _prompt_cache(deployment.version, limits),
    )


def _cpu_overhead(version: ModelVersion, limits: DeployLimits) -> int:
    """A fake model server is a small Python program: its stored 0.1 GB is all it needs, with
    no engine overhead on top (step 5 rule 28)."""
    return 0 if version.format == Engine.FAKE.value else limits.cpu_overhead_bytes


def _prompt_cache(version: ModelVersion, limits: DeployLimits) -> int:
    """llama.cpp's prompt cache ("prompt cache memory" fix, rule 4). Every CPU model but the
    fake engine runs on llama.cpp."""
    return 0 if version.format == Engine.FAKE.value else limits.llamacpp_cache_bytes


def _ref_of(deployment: Deployment) -> str:
    return model_ref(deployment.version.name, deployment.version.version)


async def _deployments_holding_memory(
    session: AsyncSession, device: Device, except_version_id
) -> list[Deployment]:
    engines = [e.value for e in Engine if device_for_engine(e) is device]
    result = await session.execute(
        select(Deployment).where(
            Deployment.engine.in_(engines),
            Deployment.state.in_([s.value for s in HOLDS_MEMORY]),
            Deployment.model_version_id != except_version_id,
        )
    )
    return list(result.scalars())


async def _deployment_for_version(
    session: AsyncSession, version_id, *, for_update: bool = False
) -> Deployment | None:
    query = (
        select(Deployment)
        .where(Deployment.model_version_id == version_id)
        .execution_options(populate_existing=True)
    )
    if for_update:
        query = query.with_for_update(of=Deployment)
    return await session.scalar(query)


async def _locked_deployment(session: AsyncSession, name: str, version: str) -> Deployment:
    found = await registry.get_version(session, name, version)
    deployment = await _deployment_for_version(session, found.id, for_update=True)
    if deployment is None:
        raise errors.NotDeployed(model_ref(name, version))
    return deployment
