"""A route list the tests control, instead of asking a real control plane."""

from fakes.keys import MODEL
from gateway.features.routing.models import ModelRoute, ReadyCopy


class FakeRoutes:
    """Callable like the real loader. Set `routes`, or `fail = True` to act like a control plane
    that is down."""

    def __init__(self, routes: list[ModelRoute]) -> None:
        self.routes = routes
        self.fail = False
        self.calls = 0

    async def __call__(self) -> list[ModelRoute]:
        self.calls += 1
        if self.fail:
            raise ConnectionError("control plane is down")
        return list(self.routes)


def ready(model: str, *urls: str, version: str = "1") -> ModelRoute:
    return ModelRoute(model, "ready", tuple(ReadyCopy(version, url) for url in urls))


def not_ready(model: str, state: str = "loading") -> ModelRoute:
    return ModelRoute(model, state, ())


def default_routes(vllm_url: str) -> list[ModelRoute]:
    return [ready(MODEL, vllm_url), ready("other-model", vllm_url)]
