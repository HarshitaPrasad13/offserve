"""Runs the cases of an eval in the background, one at a time (eval rules 12 to 15, 20).

Each case goes straight to the version's own model server, never through the gateway, so the
score belongs to exactly that version and nothing shows in the gateway's metrics."""

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from controlplane.core.names import model_ref
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import State
from controlplane.features.evals import checks, service
from controlplane.features.evals.asker import Asker, CaseFailed
from controlplane.features.evals.dataset import Case
from controlplane.features.evals.models import EvalCaseResult, EvalRun

log = logging.getLogger("controlplane.evals")

CHAT_PATH = "/v1/chat/completions"
STORED_ANSWER_CHARACTERS = 500


class EvalRunner:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        asker: Asker,
        clock: Callable[[], datetime],
    ) -> None:
        self._sessionmaker = sessionmaker
        self._asker = asker
        self._clock = clock
        self._tasks: set[asyncio.Task] = set()

    def start(self, run_id: uuid.UUID, cases: list[Case]) -> None:
        task = asyncio.create_task(self._run(run_id, cases))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def wait_idle(self) -> None:
        """Wait until every run started here has ended (tests use this)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _run(self, run_id: uuid.UUID, cases: list[Case]) -> None:
        try:
            await self._run_cases(run_id, cases)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("eval run failed", extra={"run_id": str(run_id)})
            await self._end(run_id, failed="the eval stopped because of an internal error")

    async def _run_cases(self, run_id: uuid.UUID, cases: list[Case]) -> None:
        for position, case in enumerate(cases):
            url, not_ready = await self._model_server(run_id)
            if not_ready:
                await self._end(run_id, failed=not_ready)
                return
            await self._run_case(run_id, position, case, url)
        _, not_ready = await self._model_server(run_id)
        await self._end(run_id, failed=not_ready)

    async def _model_server(self, run_id: uuid.UUID) -> tuple[str, str | None]:
        """The version's chat URL, or why the run cannot go on (eval rule 20)."""
        async with self._sessionmaker() as session:
            run = await session.get(EvalRun, run_id)
            deployment = await session.scalar(
                select(Deployment)
                .where(Deployment.model_version_id == run.model_version_id)
                .execution_options(populate_existing=True)
            )
            ref = model_ref(run.version.name, run.version.version)
        state = deployment.state if deployment else "not deployed"
        if deployment is None or state != State.READY.value or not deployment.base_url:
            return "", f"{ref} stopped being ready during the eval (state: {state})"
        return deployment.base_url + CHAT_PATH, None

    async def _run_case(self, run_id: uuid.UUID, position: int, case: Case, url: str) -> None:
        body = {
            "messages": case.messages,
            "temperature": service.TEMPERATURE,
            "max_tokens": case.max_tokens or service.DEFAULT_MAX_TOKENS,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        answer, error = None, None
        try:
            answer = await self._asker(url, body, service.CASE_TIMEOUT_SECONDS)
        except CaseFailed as exc:
            error = str(exc)
        passed = answer is not None and checks.passes(case.check, case.expected, answer)

        async with self._sessionmaker() as session:
            session.add(
                EvalCaseResult(
                    run_id=run_id,
                    position=position,
                    case_id=case.id,
                    check_kind=case.check,
                    passed=passed,
                    answer=None if answer is None else answer[:STORED_ANSWER_CHARACTERS],
                    error=error,
                )
            )
            run = await _locked_run(session, run_id)
            run.done += 1
            run.passed += int(passed)
            await session.commit()

    async def _end(self, run_id: uuid.UUID, failed: str | None) -> None:
        async with self._sessionmaker() as session:
            run = await _locked_run(session, run_id)
            if run.state != "running":
                return
            run.finished_at = self._clock()
            if failed:
                run.state, run.reason = "failed", failed
            else:
                run.state = "finished"
                run.score = round(run.passed / run.total * 100, 1)
            await session.commit()


async def _locked_run(session: AsyncSession, run_id: uuid.UUID) -> EvalRun:
    return await session.scalar(
        select(EvalRun)
        .where(EvalRun.id == run_id)
        .with_for_update(of=EvalRun)
        .execution_options(populate_existing=True)
    )
