"""Stand-ins for Docker, model health checks and the clock, so tests run without a GPU."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from controlplane.runtime.driver import ContainerSpec, ContainerStatus, NetworkMove, StartFailed

# The internal network model containers belong on (Phase 5 step 4).
MODEL_NETWORK = "offserve_models"


@dataclass
class FakeContainer:
    spec: ContainerSpec
    running: bool = True
    exit_code: int | None = None
    logs: str = ""
    networks: list[str] = field(default_factory=lambda: [MODEL_NETWORK])


@dataclass
class FakeDriver:
    """Keeps containers in a dict, by deployment ID, like Docker keeps them by label."""

    containers: dict[str, FakeContainer] = field(default_factory=dict)
    starts: list[ContainerSpec] = field(default_factory=list)
    next_start_error: str | None = None
    log_text: str = ""
    # Like Docker not answering: inspecting and listing containers raise.
    docker_down: bool = False

    async def start(self, deployment_id: str, spec: ContainerSpec) -> None:
        if self.next_start_error is not None:
            raise StartFailed(self.next_start_error)
        if deployment_id in self.containers:
            raise StartFailed(f"a container named {spec.name} already exists")
        self.starts.append(spec)
        self.containers[deployment_id] = FakeContainer(spec=spec, logs=self.log_text)

    async def remove(self, deployment_id: str) -> None:
        self.containers.pop(deployment_id, None)

    async def inspect(self, deployment_id: str) -> ContainerStatus | None:
        if self.docker_down:
            raise RuntimeError("docker is not reachable")
        container = self.containers.get(deployment_id)
        if container is None:
            return None
        return ContainerStatus(running=container.running, exit_code=container.exit_code)

    async def logs(self, deployment_id: str, tail: int) -> str | None:
        container = self.containers.get(deployment_id)
        if container is None:
            return None
        return "\n".join(container.logs.splitlines()[-tail:])

    async def managed_deployment_ids(self) -> set[str]:
        if self.docker_down:
            raise RuntimeError("docker is not reachable")
        return set(self.containers)

    async def isolate(self, deployment_id: str) -> NetworkMove | None:
        container = self.containers.get(deployment_id)
        if container is None or container.networks == [MODEL_NETWORK]:
            return None
        left = tuple(n for n in container.networks if n != MODEL_NETWORK)
        container.networks = [MODEL_NETWORK]
        return NetworkMove(container.spec.name, left, MODEL_NETWORK)

    # Test controls, by container name (what `docker ps` shows).

    def by_name(self, name: str) -> tuple[str, FakeContainer]:
        for deployment_id, container in self.containers.items():
            if container.spec.name == name:
                return deployment_id, container
        raise KeyError(f"no container named {name}")

    def kill(self, name: str, exit_code: int = 137) -> None:
        """Like `docker kill`: the container stops but still exists."""
        _, container = self.by_name(name)
        container.running = False
        container.exit_code = exit_code

    def connect_by_hand(self, name: str, network: str) -> None:
        """Like `docker network connect NETWORK NAME`."""
        self.by_name(name)[1].networks.append(network)

    def remove_by_hand(self, name: str) -> None:
        """Like `docker rm -f`: the container is gone."""
        deployment_id, _ = self.by_name(name)
        del self.containers[deployment_id]

    def names(self) -> list[str]:
        return sorted(c.spec.name for c in self.containers.values())


@dataclass
class FakeProbe:
    """Health checks answer 200 only for the URLs in `healthy`."""

    healthy_all: bool = True
    unhealthy: set[str] = field(default_factory=set)
    asked: list[str] = field(default_factory=list)

    async def __call__(self, url: str) -> bool:
        self.asked.append(url)
        return self.healthy_all and not any(url.startswith(u) for u in self.unhealthy)


@dataclass
class FakeClock:
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@dataclass
class FakeBusy:
    """How many requests the model servers say they are working on (running plus queued).

    `count` is the answer of every server: a number, or None for a server that does not say
    (no answer, or no metrics page). `asked` records each question as (url, metric names)."""

    count: int | None = 0
    asked: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)

    async def __call__(self, url: str, metric_names: tuple[str, ...]) -> int | None:
        self.asked.append((url, metric_names))
        return self.count
