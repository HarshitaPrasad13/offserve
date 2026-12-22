"""Prometheus metrics for the control plane. Labels are only model and state: never teams,
versions, deployment IDs, failure reasons, logs, paths or tokens.

The deployment counts are read from the database at each scrape, so they always match
`platform status`. The restart and loop numbers are counted in this one process and start
again at 0 when the control plane restarts.
"""

from collections.abc import Iterable, Iterator

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.states import State
from controlplane.features.registry.models import Model, ModelVersion

# Prometheus text format 0.0.4, which every Prometheus version reads.
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
# Seconds. A pass inspects every container (milliseconds each); starting one or saving its
# logs can take seconds.
LOOP_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)

Counts = dict[str, dict[str, int]]  # model -> state -> number of deployments


class _DeploymentCounts(Collector):
    """Publishes the counts last read from the database, with all 7 states for each model."""

    def __init__(self) -> None:
        self.counts: Counts = {}

    def collect(self) -> Iterator[GaugeMetricFamily]:
        family = GaugeMetricFamily(
            "controlplane_deployments",
            "Deployments of each model in each state, read from the database.",
            labels=("model", "state"),
        )
        for model, states in sorted(self.counts.items()):
            for state in State:
                family.add_metric((model, state.value), states.get(state.value, 0))
        yield family


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self._deployments = _DeploymentCounts()
        self.registry.register(self._deployments)
        self.restarts = Counter(
            "controlplane_restarts",
            "Crashes the deployment loop handled: exited, failed to start, or not ready in time.",
            ("model",),
            registry=self.registry,
        )
        self.reconcile_errors = Counter(
            "controlplane_reconcile_errors",
            "Deployment loop failures: a deployment's step, or a whole pass, raised an error.",
            registry=self.registry,
        )
        self.reconcile_duration = Histogram(
            "controlplane_reconcile_duration_seconds",
            "Time each pass of the deployment loop took, failed passes included.",
            buckets=LOOP_BUCKETS,
            registry=self.registry,
        )

    async def render(self, session: AsyncSession) -> bytes:
        """Read the deployment counts, then the whole page. Raises if the database fails."""
        rows = await session.execute(
            select(Model.name, Deployment.state, func.count())
            .select_from(Deployment)
            .join(ModelVersion, Deployment.model_version_id == ModelVersion.id)
            .join(Model, ModelVersion.model_id == Model.id)
            .group_by(Model.name, Deployment.state)
        )
        counts: Counts = {}
        for model, state, number in rows:
            counts.setdefault(model, {})[state] = number
        self._show_restarts_from_zero(counts)
        # No await between these two lines, so a second scrape cannot mix in its counts.
        self._deployments.counts = counts
        return generate_latest(self.registry)

    def _show_restarts_from_zero(self, models: Iterable[str]) -> None:
        for model in models:
            self.restarts.labels(model)
