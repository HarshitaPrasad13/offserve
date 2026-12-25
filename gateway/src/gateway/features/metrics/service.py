"""Prometheus metrics for the gateway. Labels are only team and model (and, for the rollout
numbers, model and state; for the upstream retries, model only): never prompts, answers, keys,
versions, paths, status codes or request IDs.

Each gateway app has its own registry, kept in this one process. That is why the gateway runs
exactly one worker: a second worker would keep its own, separate counts.
"""

import time
from collections.abc import Callable

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from starlette.types import ASGIApp, Receive, Scope, Send

from gateway.core.request_context import RequestContext

# Prometheus text format 0.0.4, which every Prometheus version reads.
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# Machinery, not user traffic: Prometheus scrapes and Docker health checks.
NOT_COUNTED = frozenset({"/metrics", "/healthz"})

LABELS = ("team", "model")
# Phase 4 step 5: rollout numbers per side. `state` is "stable" or "canary", never a version.
ROLLOUT_LABELS = ("model", "state")
# No valid API key, or no model in the request.
NONE = "none"
# A model name the gateway does not know: user-typed text never becomes a label.
OTHER = "other"
# Seconds. Chats on the CPU laptop took from 0.3 s to 39 s (docs/inventory.md).
DURATION_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)
# Seconds. Rollout durations only: finer steps below 1 s, so the control plane's p95
# estimate for short chats does not jump by 2x between buckets.
ROLLOUT_DURATION_BUCKETS = (
    0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1, 2.5, 5, 10, 30, 60, 120
)  # fmt: skip
# Seconds. A whole short chat took 0.3 s on the CPU laptop; long prompts take seconds.
TTFT_BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30)
# Tokens per second. The CPU laptop writes 26 to 49; a GPU writes hundreds.
SPEED_BUCKETS = (1, 2, 5, 10, 20, 30, 50, 75, 100, 150, 200, 300)
# Seconds between two streamed content chunks. 26 to 49 tokens/s on the CPU laptop is 20 to
# 38 ms per token, so the steps are finest there.
TBT_BUCKETS = (0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05, 0.075, 0.1, 0.25, 0.5, 1)


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests_total = Counter(
            "gateway_requests",
            "Requests the gateway finished, whatever their status.",
            LABELS,
            registry=self.registry,
        )
        self.duration = Histogram(
            "gateway_request_duration_seconds",
            "Time from a request's arrival to the end of its response (or of its stream).",
            LABELS,
            buckets=DURATION_BUCKETS,
            registry=self.registry,
        )
        self.client_errors = Counter(
            "gateway_client_errors",
            "Requests answered with a 4xx status (bad key, unknown model, rate limit, ...).",
            LABELS,
            registry=self.registry,
        )
        self.server_errors = Counter(
            "gateway_server_errors",
            "Requests answered with a 5xx status, or streams that broke after their 200.",
            LABELS,
            registry=self.registry,
        )
        self.ttft = Histogram(
            "gateway_time_to_first_token_seconds",
            "Streamed chats: time from a request's arrival to its first content chunk.",
            LABELS,
            buckets=TTFT_BUCKETS,
            registry=self.registry,
        )
        self.speed = Histogram(
            "gateway_tokens_per_second",
            "Streamed chats that finished: (completion tokens - 1) / first-to-last chunk time.",
            LABELS,
            buckets=SPEED_BUCKETS,
            registry=self.registry,
        )
        self.time_between_tokens = Histogram(
            "gateway_time_between_tokens_seconds",
            "Streamed chats: gap between two consecutive content chunks, recorded as each is sent.",
            LABELS,
            buckets=TBT_BUCKETS,
            registry=self.registry,
        )
        self.completion_tokens = Counter(
            "gateway_completion_tokens",
            "Completion tokens the model servers reported, streamed or not.",
            LABELS,
            registry=self.registry,
        )

        self.upstream_retries = Counter(
            "gateway_upstream_retries",
            "Chats sent to the model server a second time because it dropped the first try "
            "before answering.",
            ("model",),
            registry=self.registry,
        )
        self.rollout_requests = Counter(
            "gateway_rollout_requests",
            "During a rollout's canary: chats finished, per side (stable or canary).",
            ROLLOUT_LABELS,
            registry=self.registry,
        )
        self.rollout_server_errors = Counter(
            "gateway_rollout_server_errors",
            "During a rollout's canary: chats answered with a 5xx (or broken streams), per side.",
            ROLLOUT_LABELS,
            registry=self.registry,
        )
        self.rollout_duration = Histogram(
            "gateway_rollout_request_duration_seconds",
            "During a rollout's canary: time from a chat's arrival to its end, per side.",
            ROLLOUT_LABELS,
            buckets=ROLLOUT_DURATION_BUCKETS,
            registry=self.registry,
        )

    def render(self) -> bytes:
        return generate_latest(self.registry)

    def record(self, team: str, model: str, seconds: float, status: int, broke: bool) -> None:
        self.requests_total.labels(team, model).inc()
        self.duration.labels(team, model).observe(seconds)
        if status >= 500 or broke:
            self.server_errors.labels(team, model).inc()
        elif status >= 400:
            self.client_errors.labels(team, model).inc()

    def record_rollout(
        self, model: str, side: str, seconds: float, status: int, broke: bool
    ) -> None:
        """One chat answered by the stable or the canary side of a rollout."""
        self.rollout_requests.labels(model, side).inc()
        self.rollout_duration.labels(model, side).observe(seconds)
        if status >= 500 or broke:
            self.rollout_server_errors.labels(model, side).inc()

    def record_tokens(self, team: str, model: str, ctx: RequestContext, status: int) -> None:
        """Time to first token, writing speed and completion tokens of one chat."""
        tokens = ctx.completion_tokens
        reported = isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= 0
        if reported:
            self.completion_tokens.labels(team, model).inc(tokens)
        if not ctx.stream or status != 200 or ctx.first_chunk_at is None:
            return
        self.ttft.labels(team, model).observe(ctx.first_chunk_at - ctx.started)
        # Only streams that ended normally; one token, or no time, gives no speed.
        finished = ctx.stream_finished and ctx.error_code is None
        writing = (ctx.last_chunk_at or ctx.first_chunk_at) - ctx.first_chunk_at
        if finished and reported and tokens >= 2 and writing > 0:
            self.speed.labels(team, model).observe((tokens - 1) / writing)


class MetricsMiddleware:
    """Records each request once, when it has finished (after the last streamed chunk).

    Runs inside RequestContextMiddleware, so the request's team, model and status are known.
    `known_model` says whether a model name is in the gateway's model list (ready or not).
    """

    def __init__(self, app: ASGIApp, metrics: Metrics, known_model: Callable[[str], bool]) -> None:
        self.app = app
        self.metrics = metrics
        self.known_model = known_model

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in NOT_COUNTED:
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        crashed = False
        ctx: RequestContext = scope["state"]["ctx"]
        ctx.on_chunk_gap = self._gap_recorder(ctx)
        try:
            await self.app(scope, receive, send)
        except Exception:
            crashed = True  # RequestContextMiddleware turns this into a 500
            raise
        finally:
            status = 500 if crashed or ctx.status is None else ctx.status
            team, model = ctx.team or NONE, self._model_label(ctx.model)
            self.metrics.record_tokens(team, model, ctx, status)
            seconds = time.monotonic() - started
            # A stream that failed after its 200 header: the gateway sent an error event.
            broke = status < 400 and ctx.error_code is not None
            self.metrics.record(team=team, model=model, seconds=seconds, status=status, broke=broke)
            if ctx.upstream_retries:
                self.metrics.upstream_retries.labels(model).inc(ctx.upstream_retries)
            if ctx.rollout_side is not None and model not in (NONE, OTHER):
                self.metrics.record_rollout(model, ctx.rollout_side, seconds, status, broke)

    def _gap_recorder(self, ctx: RequestContext) -> Callable[[float], None]:
        """Records each gap right away, so a long answer shows while it is being written.
        Team and model are known by the first gap (the stream starts after both checks)."""
        child = None

        def record(seconds: float) -> None:
            nonlocal child
            if child is None:
                labels = (ctx.team or NONE, self._model_label(ctx.model))
                child = self.metrics.time_between_tokens.labels(*labels)
            child.observe(seconds)

        return record

    def _model_label(self, model: str | None) -> str:
        if model is None:
            return NONE
        return model if self.known_model(model) else OTHER
