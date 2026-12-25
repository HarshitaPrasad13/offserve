"""The deployment manager's loop: make the containers match the database.

Every few seconds, for each deployment, compare what should be running (the database) with
what is running (the driver), and take one step to close the gap. Every decision is made from
those two sources, never from memory, so the loop recovers from crashes, including its own.
A PostgreSQL advisory lock makes sure only one loop works at a time.
"""

import asyncio
import contextlib
import logging
import os
import stat
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from controlplane.core.engines import Engine, FakeEngineOff
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import Desired, State, move
from controlplane.features.metrics.service import Metrics
from controlplane.runtime.driver import ContainerStatus, RuntimeDriver, StartFailed
from controlplane.runtime.engines import EngineAdapter, ServerPlan
from controlplane.runtime.health import BusyProbe, HealthProbe

log = logging.getLogger("controlplane.reconciler")

RECONCILER_LOCK_ID = 7_301_002
# Waits before restarting after the 1st, 2nd and later crashes in a row (rule 40).
RESTART_WAITS = (timedelta(seconds=10), timedelta(seconds=30), timedelta(seconds=60))
# 3 crashes in 10 minutes means failed (rule 41); 10 quiet minutes reset the count (rule 42).
FAILURE_WINDOW = timedelta(minutes=10)
FAILURES_BEFORE_GIVING_UP = 3
STABLE_PERIOD = timedelta(minutes=10)
# A model still not answering after this long counts as a failed start (rule 38).
LOADING_TIMEOUT = timedelta(minutes=10)
SAVED_LOG_LINES = 50
# A draining model is never stopped sooner than this, so the gateway (which reads the route
# list every 2 seconds) has surely stopped sending it new requests (drain rule 4).
DRAIN_MINIMUM_SECONDS = 5.0

Clock = Callable[[], datetime]


def readable_by(path: Path, uid: int, gid: int) -> bool:
    """Whether a user with only this uid and gid could read the file, or every file and folder
    under the folder, at `path`: judged from the owner, group and mode bits, not from who this
    process is. Extra groups and access lists are not looked at."""

    def allowed(info: os.stat_result, need: int) -> bool:
        if uid == 0:
            return True
        if info.st_uid == uid:
            bits = (info.st_mode >> 6) & 7
        elif info.st_gid == gid:
            bits = (info.st_mode >> 3) & 7
        else:
            bits = info.st_mode & 7
        return bits & need == need

    try:
        info = path.stat()
        if not stat.S_ISDIR(info.st_mode):
            return allowed(info, 4)
        if not allowed(info, 5):
            return False
        for root, dirs, files in os.walk(path):
            for name in dirs:
                if not allowed((Path(root) / name).stat(), 5):
                    return False
            for name in files:
                if not allowed((Path(root) / name).stat(), 4):
                    return False
    except OSError:
        return False
    return True


def utc_now() -> datetime:
    return datetime.now(UTC)


class Reconciler:
    def __init__(
        self,
        *,
        engine: AsyncEngine,
        sessionmaker: async_sessionmaker[AsyncSession],
        driver: RuntimeDriver,
        adapters: dict[Engine, EngineAdapter],
        probe: HealthProbe,
        host_models_dir: str,
        busy_probe: BusyProbe | None = None,
        drain_timeout_seconds: float = 60.0,
        clock: Clock = utc_now,
        metrics: Metrics | None = None,
        after_pass: Callable[[], Awaitable[None]] | None = None,
        allow_fake_engine: bool = False,
        models_dir: str | None = None,
    ) -> None:
        self._engine = engine
        self._sessionmaker = sessionmaker
        self._driver = driver
        self._adapters = adapters
        self._probe = probe
        self._busy_probe = busy_probe
        self._drain_timeout = drain_timeout_seconds
        self._host_models_dir = host_models_dir
        self._clock = clock
        self._metrics = metrics or Metrics()
        # Runs after every pass over the deployments, under the same lock (the rollouts).
        self._after_pass = after_pass
        self._allow_fake_engine = allow_fake_engine
        # The models folder as this container sees it, to check a model's files can be read
        # by the model server's user before it starts (Phase 5 step 5, rule 20). None: no check.
        self._models_dir = models_dir

    async def run_forever(self, interval_seconds: float) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("reconcile pass failed")
            await asyncio.sleep(interval_seconds)

    async def tick(self) -> bool:
        """One pass over every deployment. Returns False if another loop holds the lock.

        Every pass is timed, failed ones too; a failed pass counts as one loop error."""
        started = time.monotonic()
        try:
            ran = await self._locked_pass()
        except Exception:
            self._metrics.reconcile_errors.inc()
            self._metrics.reconcile_duration.observe(time.monotonic() - started)
            raise
        if ran:
            self._metrics.reconcile_duration.observe(time.monotonic() - started)
        return ran

    async def _locked_pass(self) -> bool:
        async with self._engine.connect() as lock_conn:
            got_lock = await lock_conn.scalar(
                text("SELECT pg_try_advisory_lock(:id)"), {"id": RECONCILER_LOCK_ID}
            )
            await lock_conn.commit()
            if not got_lock:
                return False
            try:
                await self._reconcile_all()
                if self._after_pass is not None:
                    await self._after_pass()
            finally:
                await lock_conn.execute(
                    text("SELECT pg_advisory_unlock(:id)"), {"id": RECONCILER_LOCK_ID}
                )
                await lock_conn.commit()
        return True

    async def _reconcile_all(self) -> None:
        async with self._sessionmaker() as session:
            ids = list(await session.scalars(select(Deployment.id)))
        for deployment_id in ids:
            try:
                await self._reconcile_one(deployment_id)
            except Exception:
                self._metrics.reconcile_errors.inc()
                log.exception("reconcile failed", extra={"deployment_id": str(deployment_id)})
        await self._remove_orphans({str(i) for i in ids})
        await self._keep_models_isolated()

    async def _reconcile_one(self, deployment_id: uuid.UUID) -> None:
        # The row stays locked while this step runs, so a deploy or undeploy arriving at the
        # same moment waits for it instead of being overwritten.
        async with self._sessionmaker() as session:
            deployment = await session.scalar(
                select(Deployment)
                .where(Deployment.id == deployment_id)
                .with_for_update(of=Deployment)
                .execution_options(populate_existing=True)
            )
            if deployment is None:
                return
            await self._step(deployment)
            await session.commit()

    async def _step(self, deployment: Deployment) -> None:
        now = self._clock()
        container = await self._driver.inspect(str(deployment.id))
        state = State(deployment.state)

        if deployment.desired_state == Desired.STOPPED.value:
            if state is State.DRAINING:
                await self._drain(deployment, container, now)
            elif state is State.STOPPING:
                await self._driver.remove(str(deployment.id))
                move(deployment, State.STOPPED, now)
            return

        if state is State.PENDING:
            await self._start(deployment, container, now)
        elif state is State.RESTARTING:
            if deployment.next_attempt_at is None or now >= deployment.next_attempt_at:
                await self._start(deployment, container, now)
        elif state in (State.LOADING, State.READY):
            await self._watch_running(deployment, container, now)

    async def _drain(
        self, deployment: Deployment, container: ContainerStatus | None, now: datetime
    ) -> None:
        """Stop a draining deployment once its model server has no requests left, or when the
        time limit runs out (drain rules 4 to 8). Time counts from when draining began, which is
        stored, so a control plane restart does not reset it."""
        if container is not None and container.running and self._drain_timeout > 0:
            waited = (now - deployment.state_changed_at).total_seconds()
            if waited < min(DRAIN_MINIMUM_SECONDS, self._drain_timeout):
                return
            busy = await self._requests_in_progress(deployment)
            if busy != 0:
                if waited < self._drain_timeout:
                    return
                limit = f"stopped after the {self._drain_timeout:g} s drain limit"
                deployment.reason = (
                    f"{limit} with {busy} request(s) still running"
                    if busy is not None
                    else f"{limit}; the model server did not say whether requests were still "
                    "running"
                )
                log.warning(
                    "drain time limit reached",
                    extra={"deployment_id": str(deployment.id), "requests": busy},
                )
        # Drained, out of time, or the container is gone or exited (not a crash: it was
        # asked to stop).
        move(deployment, State.STOPPING, now)
        await self._driver.remove(str(deployment.id))
        move(deployment, State.STOPPED, now)

    async def _requests_in_progress(self, deployment: Deployment) -> int | None:
        if self._busy_probe is None:
            return None
        adapter = self._adapters[Engine(deployment.engine)]
        return await self._busy_probe(
            adapter.busy_url(self._plan(deployment)), adapter.busy_metrics
        )

    async def _watch_running(
        self, deployment: Deployment, container: ContainerStatus | None, now: datetime
    ) -> None:
        state = State(deployment.state)
        if container is None:
            # Removed from outside (for example by `./dev.sh down`): not a crash, start again.
            move(deployment, State.PENDING, now)
        elif not container.running:
            await self._fail(
                deployment, f"the container exited with code {container.exit_code}", now
            )
        elif state is State.LOADING:
            if deployment.base_url and await self._probe(self._health_url(deployment)):
                move(deployment, State.READY, now)
            elif now - deployment.state_changed_at > LOADING_TIMEOUT:
                await self._fail(
                    deployment, "the model did not become ready within 10 minutes", now
                )
        elif deployment.consecutive_failures and now - deployment.state_changed_at >= STABLE_PERIOD:
            deployment.consecutive_failures = 0

    async def _start(
        self, deployment: Deployment, leftover: ContainerStatus | None, now: datetime
    ) -> None:
        if leftover is not None:
            await self._driver.remove(str(deployment.id))
        if Engine(deployment.engine) is Engine.FAKE and not self._allow_fake_engine:
            # Never start a fake container with the switch off (step 5 rule 24).
            deployment.reason = str(FakeEngineOff())
            deployment.next_attempt_at = None
            move(deployment, State.FAILED, now)
            return
        adapter = self._adapters[Engine(deployment.engine)]
        plan = self._plan(deployment)
        spec = adapter.container_spec(plan)
        if spec.user is not None and not self._readable_by(deployment, spec.user):
            # Starting would only crash: say how to fix it instead (step 5 rule 20).
            uid = spec.user.split(":")[0]
            deployment.reason = (
                f"model files are not readable by the model server's user (uid {uid}); "
                f"run chmod -R a+rX {plan.host_model_path}"
            )
            deployment.next_attempt_at = None
            move(deployment, State.FAILED, now)
            return
        try:
            await self._driver.start(str(deployment.id), spec)
        except StartFailed as exc:
            await self._fail(deployment, f"could not start the container: {exc}", now)
            return
        deployment.base_url = adapter.base_url(plan)
        move(deployment, State.LOADING, now)

    async def _fail(self, deployment: Deployment, reason: str, now: datetime) -> None:
        """Record a crash: save the logs, then wait and restart, or give up (rules 40 to 42)."""
        logs = await self._driver.logs(str(deployment.id), SAVED_LOG_LINES)
        await self._driver.remove(str(deployment.id))
        if logs:
            deployment.saved_logs = logs
        recent = [t for t in deployment.failure_times if now - t < FAILURE_WINDOW]
        deployment.failure_times = [*recent, now]
        deployment.restart_count += 1
        self._metrics.restarts.labels(deployment.version.name).inc()
        deployment.consecutive_failures += 1
        deployment.base_url = None

        if len(deployment.failure_times) >= FAILURES_BEFORE_GIVING_UP:
            deployment.reason = (
                f"failed {FAILURES_BEFORE_GIVING_UP} times in 10 minutes; last: {reason}"
            )
            deployment.next_attempt_at = None
            move(deployment, State.FAILED, now)
            return
        wait = RESTART_WAITS[min(deployment.consecutive_failures, len(RESTART_WAITS)) - 1]
        deployment.reason = reason
        deployment.next_attempt_at = now + wait
        move(deployment, State.RESTARTING, now)

    async def _remove_orphans(self, known_ids: set[str]) -> None:
        """Containers whose deployment no longer exists (for example a deleted model)."""
        for orphan in await self._driver.managed_deployment_ids() - known_ids:
            with contextlib.suppress(Exception):
                await self._driver.remove(orphan)

    async def _keep_models_isolated(self) -> None:
        """Every model container stays on the internal model network only (Phase 5 step 4
        rule 6): one also found on another network, like a container started before step 4
        or one connected by hand, is moved back without a restart."""
        for deployment_id in await self._driver.managed_deployment_ids():
            try:
                moved = await self._driver.isolate(deployment_id)
            except Exception:
                self._metrics.reconcile_errors.inc()
                log.exception("network check failed", extra={"deployment_id": deployment_id})
                continue
            for network in moved.left if moved else ():
                log.warning(
                    "model container %s was on network %s; moved to %s",
                    moved.container,
                    network,
                    moved.network,
                )

    def _readable_by(self, deployment: Deployment, user: str) -> bool:
        if self._models_dir is None:
            return True
        uid, _, gid = user.partition(":")
        path = Path(self._models_dir) / deployment.version.path
        return readable_by(path, int(uid), int(gid or uid))

    def _plan(self, deployment: Deployment) -> ServerPlan:
        version = deployment.version
        return ServerPlan(
            deployment_id=str(deployment.id),
            model_name=version.name,
            version=version.version,
            host_model_path=f"{self._host_models_dir.rstrip('/')}/{version.path}",
            max_model_len=deployment.max_model_len,
            gpu_share=deployment.gpu_share,
        )

    def _health_url(self, deployment: Deployment) -> str:
        return self._adapters[Engine(deployment.engine)].health_url(self._plan(deployment))
