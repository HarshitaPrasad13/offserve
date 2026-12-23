"""Reading the gateway's rollout numbers (Phase 4 step 5, rules 9 to 14 and 18).

The gateway counts, per model and per side (`stable` or `canary`): finished chats, server
errors (5xx) and a histogram of chat durations. The control plane reads its /metrics page
directly, not through Prometheus, so a step counts exactly the chats since it began.
"""

import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from prometheus_client.parser import text_string_to_metric_families

log = logging.getLogger("controlplane.rollouts")

REQUESTS = "gateway_rollout_requests_total"
ERRORS = "gateway_rollout_server_errors_total"
DURATION_BUCKET = "gateway_rollout_request_duration_seconds_bucket"
SIDES = ("stable", "canary")
TIMEOUT_SECONDS = 2.0


@dataclass(frozen=True)
class SideCounts:
    """Counts of one side since the gateway started. `buckets`: (upper bound in seconds,
    chats at most that long), as Prometheus histograms keep them."""

    requests: float
    errors: float
    buckets: tuple[tuple[float, float], ...]

    def minus(self, earlier: "SideCounts") -> "SideCounts":
        before = dict(earlier.buckets)
        return SideCounts(
            requests=self.requests - earlier.requests,
            errors=self.errors - earlier.errors,
            buckets=tuple((le, n - before.get(le, 0.0)) for le, n in self.buckets),
        )

    def went_down_from(self, earlier: "SideCounts") -> bool:
        """True after a gateway restart: its counts start again from 0."""
        return self.requests < earlier.requests or self.errors < earlier.errors

    def p95(self) -> float | None:
        """The 95th percentile, estimated inside its bucket the way Prometheus's
        histogram_quantile does; None with no chats."""
        if self.requests <= 0:
            return None
        rank = 0.95 * self.requests
        lower, below = 0.0, 0.0
        for le, count in sorted(self.buckets):
            if count >= rank:
                if math.isinf(le):
                    # Above the highest bucket: its upper bound is the best estimate.
                    return lower
                inside = count - below
                return lower + (le - lower) * (rank - below) / inside if inside else le
            lower, below = le, count
        return lower

    def to_json(self) -> dict:
        return {
            "requests": self.requests,
            "errors": self.errors,
            # JSON has no infinity: +Inf is stored as the text "+Inf".
            "buckets": [["+Inf" if math.isinf(le) else le, n] for le, n in self.buckets],
        }

    @classmethod
    def from_json(cls, data: dict) -> "SideCounts":
        return cls(
            requests=data["requests"],
            errors=data["errors"],
            buckets=tuple(
                (math.inf if le == "+Inf" else float(le), float(n)) for le, n in data["buckets"]
            ),
        )


EMPTY = SideCounts(0.0, 0.0, ())

# Reads one model's counts per side; None when the gateway cannot be read (rule 18).
GatewayMetrics = Callable[[str], Awaitable[dict[str, SideCounts] | None]]


def parse(text: str, model: str) -> dict[str, SideCounts]:
    requests = dict.fromkeys(SIDES, 0.0)
    errors = dict.fromkeys(SIDES, 0.0)
    buckets: dict[str, dict[float, float]] = {side: {} for side in SIDES}
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            if sample.labels.get("model") != model or sample.labels.get("state") not in SIDES:
                continue
            side = sample.labels["state"]
            if sample.name == REQUESTS:
                requests[side] = sample.value
            elif sample.name == ERRORS:
                errors[side] = sample.value
            elif sample.name == DURATION_BUCKET:
                buckets[side][float(sample.labels["le"])] = sample.value
    return {
        side: SideCounts(requests[side], errors[side], tuple(sorted(buckets[side].items())))
        for side in SIDES
    }


def http_gateway_metrics(client: httpx.AsyncClient, gateway_url: str, token: str) -> GatewayMetrics:
    """Reads the page with METRICS_TOKEN (Phase 5 step 3 rule 13). A refused token is a 401,
    so the numbers are unreadable, as when the gateway is down (rule 18)."""
    headers = {"Authorization": f"Bearer {token}"}

    async def read(model: str) -> dict[str, SideCounts] | None:
        try:
            response = await client.get(
                gateway_url.rstrip("/") + "/metrics", headers=headers, timeout=TIMEOUT_SECONDS
            )
            response.raise_for_status()
            return parse(response.text, model)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("gateway metrics unreadable", extra={"error": type(exc).__name__})
            return None

    return read
