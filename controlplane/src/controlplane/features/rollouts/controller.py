"""The rollout controller: one step for each rollout in progress, on every pass of the
deployment loop (Phase 4 step 4, rules 6 to 10, 14 and 15; step 5, rules 1 to 18).

Like the deployment loop, every decision is made from the database (the rollout, its two
deployments and its eval run) and from the gateway's counts, never from memory, so a control
plane restart continues where it stopped.
"""

import logging
import math
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from controlplane.core import audit
from controlplane.core.engines import FakeEngineOff
from controlplane.core.names import model_ref
from controlplane.features.deployments import service as deployments
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import Desired, State
from controlplane.features.evals import service as evals
from controlplane.features.evals.errors import EvalError
from controlplane.features.evals.models import EvalRun
from controlplane.features.evals.runner import EvalRunner
from controlplane.features.registry.errors import RegistryError
from controlplane.features.rollouts import service
from controlplane.features.rollouts.gateway_metrics import GatewayMetrics, SideCounts
from controlplane.features.rollouts.models import Rollout, RolloutState
from controlplane.features.traffic import service as traffic

log = logging.getLogger("controlplane.rollouts")

# A rollout can take several steps in one pass (for example: failed to start, so roll back,
# and the new version is already stopped). This bounds the loop.
MAX_STEPS_PER_PASS = 5
# Step 5 rule 13: the canary may have up to 5 percentage points more server errors.
ERROR_RATE_ALLOWANCE = 0.05
# Step 5 rule 14: roll back on speed only when the canary's p95 chat time is above 1.5 times
# the stable side's AND at least 0.25 s slower (a tiny gap is noise on a CPU laptop).
SPEED_LIMIT = 1.5
SPEED_MIN_GAP_SECONDS = 0.25


@dataclass(frozen=True)
class GateRuntime:
    """What the eval gate needs: where datasets are, and the runner that scores a version."""

    evals_dir: str
    runner: EvalRunner
    allow_fake_engine: bool


class RolloutController:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        clock: Callable[[], datetime],
        gate: GateRuntime,
        gateway_metrics: GatewayMetrics,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock
        self._gate = gate
        self._gateway_metrics = gateway_metrics

    async def tick(self) -> None:
        async with self._sessionmaker() as session:
            ids = await service.active_rollout_ids(session)
        for rollout_id in ids:
            try:
                await self._advance(rollout_id)
            except Exception:
                log.exception("rollout step failed", extra={"rollout_id": str(rollout_id)})

    async def _advance(self, rollout_id: uuid.UUID) -> None:
        async with self._sessionmaker() as session:
            for _ in range(MAX_STEPS_PER_PASS):
                rollout = await session.scalar(
                    select(Rollout)
                    .where(Rollout.id == rollout_id)
                    .with_for_update(of=Rollout)
                    .execution_options(populate_existing=True)
                )
                if rollout is None or not await self._step(session, rollout):
                    await session.commit()
                    return
                await session.commit()

    async def _step(self, session: AsyncSession, rollout: Rollout) -> bool:
        """Take at most one step. Returns True if the rollout moved (state or share)."""
        now = self._clock()
        new = await _deployment(session, rollout.new_version_id)
        old = await _deployment(session, rollout.old_version_id)
        state = RolloutState(rollout.state)
        if state is RolloutState.PENDING:
            return await self._pending(session, rollout, new, now)
        if state is RolloutState.EVALUATING:
            return await self._evaluating(session, rollout, now)
        if state is RolloutState.CANARY:
            return await self._canary(session, rollout, new, old, now)
        if state is RolloutState.FINISHING:
            return await self._finishing(session, rollout, old, now)
        if state is RolloutState.ROLLING_BACK:
            return await self._rolling_back(session, rollout, new, old, now)
        return False

    # ---- starting and the eval gate ----

    async def _pending(self, session, rollout: Rollout, new, now: datetime) -> bool:
        if new is not None and new.state == State.READY.value:
            await self._start_eval(session, rollout, now)
            return True
        if new is None or new.state in (State.FAILED.value, State.STOPPED.value):
            # Step 4 rule 9: the new version could not start.
            detail = new.reason if new is not None and new.reason else "it is not deployed"
            rollout.reason = f"{self._new_ref(rollout)} failed to start: {detail}"
            await self._roll_back(session, rollout, now)
            await _record(session, "rollouts.auto-rollback", rollout, now)
            return True
        return False

    async def _start_eval(self, session, rollout: Rollout, now: datetime) -> None:
        """Score the new version on the rollout's dataset (step 5 rule 1)."""
        rollout_id = rollout.id
        try:
            started = await evals.start_run(
                session,
                self._gate.evals_dir,
                rollout.name,
                rollout.new_version,
                f"{rollout.dataset}:{rollout.dataset_version}",
                now,
                allow_fake_engine=self._gate.allow_fake_engine,
            )
        except (EvalError, RegistryError, FakeEngineOff) as exc:
            await session.rollback()
            rollout = await _locked(session, rollout_id)
            await self._fail_eval(
                session, rollout, f"the eval of {self._new_ref(rollout)} failed: {exc}", now
            )
            return
        self._gate.runner.start(started.run.id, started.dataset.cases)
        rollout = await _locked(session, rollout_id)
        rollout.eval_run_id = started.run.id
        rollout.state = RolloutState.EVALUATING.value

    async def _evaluating(self, session, rollout: Rollout, now: datetime) -> bool:
        run = await session.scalar(
            select(EvalRun)
            .where(EvalRun.id == rollout.eval_run_id)
            .execution_options(populate_existing=True)
        )
        if run is None:
            await self._start_eval(session, rollout, now)
            return True
        if run.state == "running":
            return False
        if run.state == "failed":
            if run.reason == evals.INTERRUPTED:
                # A control plane restart is not the new version's fault: score it again.
                await self._start_eval(session, rollout, now)
                return True
            await self._fail_eval(
                session, rollout, f"the eval of {self._new_ref(rollout)} failed: {run.reason}", now
            )
            return True
        score = run.score or 0.0
        rollout.eval_score = score
        pass_mark = rollout.pass_mark or 0.0
        if score + 1e-9 >= pass_mark:
            # Step 5 rule 7: the canary starts.
            await self._set_share(session, rollout, rollout.canary_percent, now)
            rollout.state = RolloutState.CANARY.value
            rollout.reason = f"eval passed: {score:.1f} ≥ {pass_mark:.1f}"
            await _record(session, "rollouts.gate-passed", rollout, now)
            return True
        margin = round((rollout.old_score or 0.0) - pass_mark, 1)
        await self._fail_eval(
            session,
            rollout,
            f"{self._new_ref(rollout)} scored {score:.1f} on {rollout.dataset} "
            f"v{rollout.dataset_version}, below the pass mark {pass_mark:.1f} "
            f"({model_ref(rollout.name, rollout.old_version)} scored "
            f"{rollout.old_score or 0.0:.1f}, margin {margin:g})",
            now,
        )
        return True

    async def _fail_eval(self, session, rollout: Rollout, reason: str, now: datetime) -> None:
        """Step 5 rule 6: the new version never gets traffic and is undeployed."""
        rollout.state = RolloutState.FAILED_EVAL.value
        rollout.reason = reason
        rollout.traffic_percent = 0
        rollout.finished_at = now
        await _record(session, "rollouts.gate-failed", rollout, now, result="failed")
        new = await _deployment(session, rollout.new_version_id)
        if new is not None and new.desired_state == Desired.RUNNING.value:
            await deployments.undeploy(
                session, rollout.name, rollout.new_version, now, commit=False
            )

    # ---- the canary ----

    async def _canary(self, session, rollout: Rollout, new, old, now: datetime) -> bool:
        # Step 5 rule 15: a dead canary rolls back at once, numbers or not.
        if new is None or new.state in (State.RESTARTING.value, State.FAILED.value):
            state = new.state if new is not None else "gone"
            rollout.reason = f"auto rollback: {self._new_ref(rollout)} is {state} during the canary"
            await self._roll_back(session, rollout, now)
            await _record(session, "rollouts.auto-rollback", rollout, now)
            return True

        counts = await self._gateway_metrics(rollout.name)
        if counts is None:
            return False  # rule 18: without numbers, neither advance nor roll back
        stable, canary = counts.get("stable"), counts.get("canary")
        if stable is None or canary is None:
            return False
        start = _step_start(rollout)
        if start is None or stable.went_down_from(start[0]) or canary.went_down_from(start[1]):
            # No starting counts yet, or the gateway restarted: count from now (rule 18).
            _store_step_start(rollout, stable, canary)
            return False
        stable_now, canary_now = stable.minus(start[0]), canary.minus(start[1])
        rollout.canary_chats = int(canary_now.requests)

        if canary_now.requests >= rollout.min_requests:
            failure = self._check(rollout, stable_now, canary_now)
            if failure is not None:
                rollout.reason = f"auto rollback: {failure}"
                await self._roll_back(session, rollout, now)
                await _record(session, "rollouts.auto-rollback", rollout, now)
                return True

        started = rollout.step_started_at or now
        if now < started + timedelta(seconds=rollout.step_seconds):
            return False
        if canary_now.requests < rollout.min_requests:
            return False  # rule 17: wait for enough canary chats
        if rollout.traffic_percent < rollout.then_percent:
            await self._set_share(session, rollout, rollout.then_percent, now)
            return True
        # Step 4 rule 8: 100% to the new version, and the old one drains.
        await self._set_share(session, rollout, 100, now)
        rollout.state = RolloutState.FINISHING.value
        if old is not None and old.desired_state == Desired.RUNNING.value:
            await deployments.undeploy(
                session, rollout.name, rollout.old_version, now, commit=False
            )
        return True

    @staticmethod
    def _check(rollout: Rollout, stable: SideCounts, canary: SideCounts) -> str | None:
        """The error check (rule 13), then the speed check (rule 14); None when both pass."""
        canary_rate = canary.errors / canary.requests
        stable_rate = stable.errors / stable.requests if stable.requests else 0.0
        if canary_rate > stable_rate + ERROR_RATE_ALLOWANCE + 1e-9:
            return (
                f"canary error rate {canary_rate * 100:.1f}% "
                f"({int(canary.errors)}/{int(canary.requests)}) vs stable "
                f"{stable_rate * 100:.1f}% ({int(stable.errors)}/{int(stable.requests)}), "
                "limit +5 points"
            )
        if rollout.speed_check:
            canary_p95, stable_p95 = canary.p95(), stable.p95()
            if (
                canary_p95 is not None
                and stable_p95 is not None
                and canary_p95 > SPEED_LIMIT * stable_p95
                and canary_p95 - stable_p95 >= SPEED_MIN_GAP_SECONDS
            ):
                return (
                    f"canary p95 {_seconds(canary_p95)} vs stable p95 {_seconds(stable_p95)}, "
                    f"limit {SPEED_LIMIT:g}x and +{SPEED_MIN_GAP_SECONDS:g} s"
                )
        return None

    async def _finishing(self, session, rollout: Rollout, old, now: datetime) -> bool:
        if old is not None and old.state != State.STOPPED.value:
            return False
        await traffic.remove_split(session, rollout.model_id)
        rollout.state = RolloutState.COMPLETE.value
        rollout.finished_at = now
        rollout.reason = (
            f"reached 100%; {model_ref(rollout.name, rollout.old_version)} drained and stopped"
        )
        await _record(session, "rollouts.complete", rollout, now)
        return True

    # ---- rolling back ----

    async def _rolling_back(self, session, rollout: Rollout, new, old, now: datetime) -> bool:
        if (
            rollout.after_completion
            and new is not None
            and new.desired_state == Desired.RUNNING.value
        ):
            # Step 4 question 1: the old version was deployed again; wait until it is ready.
            if old is not None and old.state == State.READY.value:
                await self._roll_back(session, rollout, now)
                return True
            if old is None or old.state in (State.FAILED.value, State.STOPPED.value):
                # Step 4 edge case 3: the new version keeps 100%, the failed copy is stopped.
                detail = old.reason if old is not None and old.reason else "it is not deployed"
                ref = model_ref(rollout.name, rollout.old_version)
                rollout.reason = f"rollback failed: {ref} failed to start: {detail}"
                rollout.state = RolloutState.COMPLETE.value
                rollout.after_completion = False
                rollout.finished_at = now
                if old is not None and old.state != State.STOPPED.value:
                    await deployments.undeploy(
                        session, rollout.name, rollout.old_version, now, commit=False
                    )
                return True
            return False
        if new is not None and new.state != State.STOPPED.value:
            return False
        await traffic.remove_split(session, rollout.model_id)
        rollout.state = RolloutState.ROLLED_BACK.value
        rollout.finished_at = now
        return True

    async def _roll_back(self, session, rollout: Rollout, now: datetime) -> None:
        """All chats to the old version, and the new one drains (or stops, if not serving)."""
        await service.move_traffic_to_old(session, rollout, now)
        rollout.state = RolloutState.ROLLING_BACK.value
        new = await _deployment(session, rollout.new_version_id)
        if new is not None and new.desired_state == Desired.RUNNING.value:
            await deployments.undeploy(
                session, rollout.name, rollout.new_version, now, commit=False
            )

    async def _set_share(self, session, rollout: Rollout, percent: int, now: datetime) -> None:
        """The new version gets `percent` of the chats, the old one the rest (step 4 rule 7).
        A new step counts the gateway's chats from now (step 5 rule 11)."""
        if rollout.new_version_id is not None and rollout.old_version_id is not None:
            await traffic.write_split(
                session,
                rollout.model_id,
                rollout.new_version_id,
                percent,
                rollout.old_version_id,
                now,
            )
        rollout.traffic_percent = percent
        rollout.step_started_at = now
        rollout.step_counts = None
        rollout.canary_chats = 0
        counts = await self._gateway_metrics(rollout.name)
        if counts is not None and "stable" in counts and "canary" in counts:
            _store_step_start(rollout, counts["stable"], counts["canary"])

    @staticmethod
    def _new_ref(rollout: Rollout) -> str:
        return model_ref(rollout.name, rollout.new_version)


def _step_start(rollout: Rollout) -> tuple[SideCounts, SideCounts] | None:
    if not rollout.step_counts:
        return None
    data = rollout.step_counts
    return SideCounts.from_json(data["stable"]), SideCounts.from_json(data["canary"])


def _store_step_start(rollout: Rollout, stable: SideCounts, canary: SideCounts) -> None:
    rollout.step_counts = {"stable": stable.to_json(), "canary": canary.to_json()}
    rollout.canary_chats = 0


def _seconds(value: float) -> str:
    return "more than 120 s" if math.isinf(value) else f"{value:.2f} s"


async def _record(
    session: AsyncSession, action: str, rollout: Rollout, now: datetime, result: str = "ok"
) -> None:
    """The platform's own rollout decisions, in the audit log as user `system` (step 2
    question 1). Saved in the same transaction as the decision."""
    await audit.append(
        session,
        audit.Entry(
            username="system",
            role="system",
            action=action,
            target=model_ref(rollout.name, rollout.new_version),
            at=now,
            details={"reason": rollout.reason},
            result=result,
        ),
    )


async def _locked(session: AsyncSession, rollout_id) -> Rollout:
    return (
        await session.scalars(
            select(Rollout)
            .where(Rollout.id == rollout_id)
            .with_for_update(of=Rollout)
            .execution_options(populate_existing=True)
        )
    ).one()


async def _deployment(session: AsyncSession, version_id) -> Deployment | None:
    if version_id is None:
        return None
    return await session.scalar(
        select(Deployment)
        .where(Deployment.model_version_id == version_id)
        .execution_options(populate_existing=True)
    )
