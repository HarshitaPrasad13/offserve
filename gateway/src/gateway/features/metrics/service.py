"""Prometheus metrics for the gateway. Labels are never prompts, answers, keys, paths or IDs.

Each gateway app has its own registry, kept in this one process. That is why the gateway runs
exactly one worker: a second worker would keep its own, separate counts.
"""

from prometheus_client import CollectorRegistry, Counter, generate_latest
from starlette.types import ASGIApp, Receive, Scope, Send

# Prometheus text format 0.0.4, which every Prometheus version reads.
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# Machinery, not user traffic: Prometheus scrapes and Docker health checks.
NOT_COUNTED = frozenset({"/metrics", "/healthz"})


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests_total = Counter(
            "gateway_requests",
            "Requests the gateway finished, whatever their status.",
            registry=self.registry,
        )

    def render(self) -> bytes:
        return generate_latest(self.registry)


class MetricsMiddleware:
    """Counts each request once, when it has finished (after the last streamed chunk)."""

    def __init__(self, app: ASGIApp, metrics: Metrics) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in NOT_COUNTED:
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self.metrics.requests_total.inc()
