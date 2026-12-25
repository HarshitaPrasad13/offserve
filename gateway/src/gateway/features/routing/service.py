"""Where to send each request: the route table and the least-busy choice (rules 50 to 57)."""

import asyncio
import logging
import random
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable

from gateway.features.routing.models import ModelRoute, ReadyCopy

RouteLoader = Callable[[], Awaitable[list[ModelRoute]]]
log = logging.getLogger("gateway.routes")
# At most one "refused" warning per this many seconds (Phase 5 step 3 rule 6).
REFUSED_WARNING_SECONDS = 60.0
REFUSED_WARNING = "control plane refused the routes token; using the last route list"


class RoutesRefused(Exception):
    """The control plane answered 401 or 403: ROUTES_TOKEN is wrong (never shown)."""


class RouteTable:
    """The gateway's copy of the deployed models, refreshed in the background.

    If a refresh fails, the last good copy is kept, so requests keep flowing while the
    control plane is down (rule 57).
    """

    def __init__(self, loader: RouteLoader, clock: Callable[[], float] = time.monotonic) -> None:
        self._loader = loader
        self._clock = clock
        self._by_model: dict[str, ModelRoute] | None = None
        self._last_refused_warning: float | None = None

    @property
    def loaded(self) -> bool:
        return self._by_model is not None

    def lookup(self, model: str) -> ModelRoute | None:
        return (self._by_model or {}).get(model)

    def ready_models(self) -> list[str]:
        return sorted(name for name, route in (self._by_model or {}).items() if route.ready)

    async def refresh(self) -> bool:
        try:
            routes = await self._loader()
        except RoutesRefused:
            # Every 2 s while the tokens differ: one line a minute is enough.
            now = self._clock()
            last = self._last_refused_warning
            if last is None or now - last >= REFUSED_WARNING_SECONDS:
                self._last_refused_warning = now
                log.warning(REFUSED_WARNING)
            return False
        except Exception as exc:
            log.warning("route refresh failed", extra={"fields": {"error": type(exc).__name__}})
            return False
        self._by_model = {route.model: route for route in routes}
        return True

    async def refresh_forever(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            await self.refresh()


class Lease:
    """One request in progress on one copy. Release it once, when the answer is finished."""

    def __init__(self, balancer: "Balancer", copy: ReadyCopy) -> None:
        self.copy = copy
        self._balancer = balancer
        self._released = False

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._balancer.finished(self.copy.url)


class Balancer:
    """Counts requests in progress per copy and picks the least busy one (rule 54).

    Simple and good for LLMs: answers vary from milliseconds to minutes, so counting what is
    in progress beats taking turns.
    """

    def __init__(self) -> None:
        self._in_flight: defaultdict[str, int] = defaultdict(int)

    def acquire(self, route: ModelRoute) -> Lease:
        copy = min(candidates(route), key=lambda c: self._in_flight[c.url])
        self._in_flight[copy.url] += 1
        return Lease(self, copy)

    def finished(self, url: str) -> None:
        self._in_flight[url] -= 1

    def in_flight(self, url: str) -> int:
        return self._in_flight[url]


def candidates(route: ModelRoute) -> tuple[ReadyCopy, ...]:
    """The ready copies this chat may go to (Phase 4 traffic split, split rules 7 to 11).

    Without a split: every ready copy. With one: pick a version at random by its percent,
    then its copies. A version in the split with no ready copy gives its share to the other;
    if neither has one, every ready copy is used, as without a split.
    """
    if not route.split:
        return route.ready
    by_version = {
        version: tuple(c for c in route.ready if c.version == version) for version in route.split
    }
    available = [(version, route.split[version]) for version in route.split if by_version[version]]
    if not available:
        return route.ready
    versions = [version for version, _ in available]
    weights = [percent for _, percent in available]
    if sum(weights) == 0:
        # Only a 0 % version is still up: it takes the whole share (split rule 9).
        weights = [1] * len(versions)
    return by_version[random.choices(versions, weights=weights)[0]]
