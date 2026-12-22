"""Prometheus metrics for the gateway. Labels are only team and model: never prompts, answers,
keys, paths, status codes or request IDs.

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
# No valid API key, or no model in the request.
NONE = "none"
# A model name the gateway does not know: user-typed text never becomes a label.
OTHER = "other"
# Seconds. Chats on the CPU laptop took from 0.3 s to 39 s (docs/inventory.md).
DURATION_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)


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

    def render(self) -> bytes:
        return generate_latest(self.registry)

    def record(self, team: str, model: str, seconds: float, status: int, broke: bool) -> None:
        self.requests_total.labels(team, model).inc()
        self.duration.labels(team, model).observe(seconds)
        if status >= 500 or broke:
            self.server_errors.labels(team, model).inc()
        elif status >= 400:
            self.client_errors.labels(team, model).inc()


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
        try:
            await self.app(scope, receive, send)
        except Exception:
            crashed = True  # RequestContextMiddleware turns this into a 500
            raise
        finally:
            ctx: RequestContext = scope["state"]["ctx"]
            status = 500 if crashed or ctx.status is None else ctx.status
            self.metrics.record(
                team=ctx.team or NONE,
                model=self._model_label(ctx.model),
                seconds=time.monotonic() - started,
                status=status,
                # A stream that failed after its 200 header: the gateway sent an error event.
                broke=status < 400 and ctx.error_code is not None,
            )

    def _model_label(self, model: str | None) -> str:
        if model is None:
            return NONE
        return model if self.known_model(model) else OTHER
