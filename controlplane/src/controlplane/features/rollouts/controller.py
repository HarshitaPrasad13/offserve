"""The rollout controller: one step for each rollout in progress, on every pass of the
deployment loop (Phase 4 step 4, rules 6 to 10, 14 and 15).

Like the deployment loop, every decision is made from the database (the rollout and its two
deployments), never from memory, so a control plane restart continues where it stopped.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from controlplane.core.names import model_ref
from controlplane.features.deployments import service as deployments
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import Desired, State
from controlplane.features.rollouts import service
from controlplane.features.rollouts.models import Rollout, RolloutState
from controlplane.features.traffic import service as traffic

log = logging.getLogger("controlplane.rollouts")

# A rollout can take several steps in one pass (for example: failed to start, so roll back,
# and the new version is already stopped). This bounds the loop.
MAX_STEPS_PER_PASS = 5


class RolloutController:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        clock: Callable[[], datetime],
    ) -> None:
        self._sessionmaker = sessionmaker
        self._clock = clock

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
        """Take at most one step. Returns True if something changed."""
        now = self._clock()
        new = await _deployment(session, rollout.new_version_id)
        old = await _deployment(session, rollout.old_version_id)
        state = RolloutState(rollout.state)
        if state is RolloutState.PENDING:
            return await self._pending(session, rollout, new, now)
        if state is RolloutState.CANARY:
            return await self._canary(session, rollout, old, now)
        if state is RolloutState.FINISHING:
            return await self._finishing(session, rollout, old, now)
        if state is RolloutState.ROLLING_BACK:
            return await self._rolling_back(session, rollout, new, old, now)
        return False

    async def _pending(self, session, rollout: Rollout, new, now: datetime) -> bool:
        if new is not None and new.state == State.READY.value:
            await self._set_share(session, rollout, rollout.canary_percent, now)
            rollout.state = RolloutState.CANARY.value
            return True
        if new is None or new.state in (State.FAILED.value, State.STOPPED.value):
            # Rule 9: the new version could not start.
            detail = new.reason if new is not None and new.reason else "it is not deployed"
            rollout.reason = (
                f"{model_ref(rollout.name, rollout.new_version)} failed to start: {detail}"
            )
            await self._roll_back(session, rollout, now)
            return True
        return False

    async def _canary(self, session, rollout: Rollout, old, now: datetime) -> bool:
        started = rollout.step_started_at or now
        if now < started + timedelta(seconds=rollout.step_seconds):
            return False
        if rollout.traffic_percent < rollout.then_percent:
            await self._set_share(session, rollout, rollout.then_percent, now)
            return True
        # Rule 8: 100% to the new version, and the old one drains.
        await self._set_share(session, rollout, 100, now)
        rollout.state = RolloutState.FINISHING.value
        if old is not None and old.desired_state == Desired.RUNNING.value:
            await deployments.undeploy(session, rollout.name, rollout.old_version, now)
        return True

    async def _finishing(self, session, rollout: Rollout, old, now: datetime) -> bool:
        if old is not None and old.state != State.STOPPED.value:
            return False
        await traffic.remove_split(session, rollout.model_id)
        rollout.state = RolloutState.COMPLETE.value
        rollout.finished_at = now
        rollout.reason = (
            f"reached 100%; {model_ref(rollout.name, rollout.old_version)} drained and stopped"
        )
        return True

    async def _rolling_back(self, session, rollout: Rollout, new, old, now: datetime) -> bool:
        if (
            rollout.after_completion
            and new is not None
            and (new.desired_state == Desired.RUNNING.value)
        ):
            # Question 1: the old version was deployed again; wait until it is ready.
            if old is not None and old.state == State.READY.value:
                await self._roll_back(session, rollout, now)
                return True
            if old is None or old.state in (State.FAILED.value, State.STOPPED.value):
                # Edge case 3: the new version keeps 100%, the failed copy is stopped.
                detail = old.reason if old is not None and old.reason else "it is not deployed"
                ref = model_ref(rollout.name, rollout.old_version)
                rollout.reason = f"rollback failed: {ref} failed to start: {detail}"
                rollout.state = RolloutState.COMPLETE.value
                rollout.after_completion = False
                rollout.finished_at = now
                if old is not None and old.state != State.STOPPED.value:
                    await deployments.undeploy(session, rollout.name, rollout.old_version, now)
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
            await deployments.undeploy(session, rollout.name, rollout.new_version, now)

    async def _set_share(self, session, rollout: Rollout, percent: int, now: datetime) -> None:
        """The new version gets `percent` of the chats, the old one the rest (rule 7)."""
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


async def _deployment(session: AsyncSession, version_id) -> Deployment | None:
    if version_id is None:
        return None
    return await session.scalar(
        select(Deployment)
        .where(Deployment.model_version_id == version_id)
        .execution_options(populate_existing=True)
    )
