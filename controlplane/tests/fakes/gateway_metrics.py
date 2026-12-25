"""A stand-in for the gateway's rollout numbers, as the rollout controller reads them."""

from dataclasses import dataclass, field

from controlplane.features.rollouts.gateway_metrics import SideCounts

# The gateway's rollout duration buckets (seconds), plus +Inf.
BUCKETS = (
    0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1, 2.5, 5, 10, 30, 60, 120, float("inf")
)  # fmt: skip


@dataclass
class _Side:
    requests: int = 0
    errors: int = 0
    durations: list[float] = field(default_factory=list)

    def counts(self) -> SideCounts:
        cumulative = tuple((le, sum(1 for d in self.durations if d <= le)) for le in BUCKETS)
        return SideCounts(requests=self.requests, errors=self.errors, buckets=cumulative)


@dataclass
class FakeGatewayMetrics:
    """Counts per side ("stable" or "canary"). `down = True` acts like an unreachable
    gateway; `restart()` acts like a gateway restart (every count back to 0)."""

    sides: dict[str, _Side] = field(default_factory=lambda: {"stable": _Side(), "canary": _Side()})
    down: bool = False
    asked: list[str] = field(default_factory=list)
    # Each read first adds 20 healthy canary chats and 180 stable ones, so steps never wait
    # for chats (for tests about other rules).
    auto_chats: bool = False

    def add(self, side: str, chats: int, errors: int = 0, seconds: float = 0.2) -> None:
        target = self.sides[side]
        target.requests += chats
        target.errors += errors
        target.durations.extend([seconds] * chats)

    def restart(self) -> None:
        self.sides = {"stable": _Side(), "canary": _Side()}

    async def __call__(self, model: str) -> dict[str, SideCounts] | None:
        self.asked.append(model)
        if self.auto_chats:
            self.add("canary", 20)
            self.add("stable", 180)
        if self.down:
            return None
        return {side: s.counts() for side, s in self.sides.items()}
