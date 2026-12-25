"""Shared fixtures: a fake vLLM on a real port, and gateway clients routed to it."""

import contextlib

import httpx
import pytest

from fakes import fake_vllm
from fakes.keys import fake_key_loader
from fakes.routes import FakeRoutes, default_routes
from fakes.tokens import METRICS_TOKEN, ROUTES_TOKEN
from gateway.core.config import Settings
from gateway.main import create_app
from support import ServerThread


@pytest.fixture(scope="session")
def vllm_url():
    with ServerThread(fake_vllm.app) as server:
        yield server.url


@pytest.fixture(autouse=True)
def _reset_fake_vllm():
    fake_vllm.calls.clear()
    fake_vllm.stream_closed_early.clear()


@pytest.fixture(autouse=True)
def _internal_tokens(monkeypatch):
    """The gateway needs both internal tokens to start (Phase 5 step 3 rule 4)."""
    monkeypatch.setenv("GATEWAY_ROUTES_TOKEN", ROUTES_TOKEN)
    monkeypatch.setenv("GATEWAY_METRICS_TOKEN", METRICS_TOKEN)


@pytest.fixture
def make_settings():
    def make(**overrides) -> Settings:
        return Settings(**overrides)

    return make


@pytest.fixture
def routes(vllm_url) -> FakeRoutes:
    """By default qwen3-0.6b and other-model are both ready, on the fake vLLM."""
    return FakeRoutes(default_routes(vllm_url))


@pytest.fixture
async def make_client(make_settings, routes):
    """Factory: a gateway (lifespan running) behind an in-process httpx client."""
    async with contextlib.AsyncExitStack() as stack:

        async def make(
            key_loader=fake_key_loader, route_loader=routes, **overrides
        ) -> httpx.AsyncClient:
            app = create_app(
                settings=make_settings(**overrides),
                key_loader=key_loader,
                route_loader=route_loader,
            )
            await stack.enter_async_context(app.router.lifespan_context(app))
            transport = httpx.ASGITransport(app=app)
            return await stack.enter_async_context(
                httpx.AsyncClient(transport=transport, base_url="http://gateway")
            )

        yield make


@pytest.fixture
async def client(make_client) -> httpx.AsyncClient:
    return await make_client()
