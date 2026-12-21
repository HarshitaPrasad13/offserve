"""Where to send each request: the route table and the least-busy choice (rules 50 to 57)."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable

from gateway.features.routing.models import ModelRoute, ReadyCopy

RouteLoader = Callable[[], Awaitable[list[ModelRoute]]]
log = logging.getLogger("gateway.routes")


class RouteTable:
    """The gateway's copy of the deployed models, refreshed in the background.

    If a refresh fails, the last good copy is kept, so requests keep flowing while the
    control plane is down (rule 57).
    """

    def __init__(self, loader: RouteLoader) -> None:
        self._loader = loader
        self._by_model: dict[str, ModelRoute] | None = None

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
        copy = min(route.ready, key=lambda c: self._in_flight[c.url])
        self._in_flight[copy.url] += 1
        return Lease(self, copy)

    def finished(self, url: str) -> None:
        self._in_flight[url] -= 1

    def in_flight(self, url: str) -> int:
        return self._in_flight[url]
