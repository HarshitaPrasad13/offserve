"""Phase 4 step 5: the gateway's rollout numbers (rules 9, 10 and 20). Each test name starts
with the number of the approved step 5 rule it checks.

Version 1 (stable) and version 2 (canary) run on two fake model servers on two ports."""

import contextlib
from collections import Counter

import httpx
import pytest

from fakes import fake_vllm
from fakes.keys import MODEL, auth
from fakes.routes import FakeRoutes
from fakes.tokens import ROUTES_TOKEN, metrics_auth
from gateway.core.config import Settings
from gateway.features.auth.models import KeyRecord
from gateway.features.auth.service import hash_key
from gateway.features.routing.models import ModelRoute, ReadyCopy
from gateway.features.routing.repository import controlplane_route_loader
from gateway.main import create_app
from support import CHAT, ServerThread, chat_body, scrape, value

BIG_KEY = "sk-os-big-limit-test-key-44444444444444444"
ROLLOUT_METRICS = (
    "gateway_rollout_requests_total",
    "gateway_rollout_server_errors_total",
    "gateway_rollout_request_duration_seconds_count",
)


async def _keys() -> list[KeyRecord]:
    return [KeyRecord(hash_key(BIG_KEY), BIG_KEY[:12], "big", ("*",), 100_000, 100_000.0)]


@pytest.fixture(scope="module")
def servers():
    with ServerThread(fake_vllm.app) as a, ServerThread(fake_vllm.app) as b:
        yield {"1": a.url, "2": b.url}


def _host(url: str) -> str:
    return httpx.URL(url).netloc.decode()


@pytest.fixture
async def gateway():
    async with contextlib.AsyncExitStack() as stack:

        async def make(route_loader) -> httpx.AsyncClient:
            app = create_app(settings=Settings(), key_loader=_keys, route_loader=route_loader)
            await stack.enter_async_context(app.router.lifespan_context(app))
            return await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw")
            )

        yield make


def _route(servers, split, canary) -> ModelRoute:
    copies = tuple(ReadyCopy(v, url) for v, url in servers.items())
    return ModelRoute(MODEL, "ready", copies, split, canary)


async def _chats(client, count: int, **extra) -> None:
    for _ in range(count):
        await client.post(CHAT, headers=auth(BIG_KEY), json=chat_body(**extra))


# ---- rule 9: requests, server errors and durations, per side ----


async def test_gate_rule9_chats_are_counted_per_side_during_a_canary(gateway, servers) -> None:
    client = await gateway(FakeRoutes([_route(servers, {"2": 50, "1": 50}, "2")]))

    await _chats(client, 40)

    reached = Counter(c["host"] for c in fake_vllm.calls)
    found = await scrape(client)
    canary = value(found, "gateway_rollout_requests_total", model=MODEL, state="canary")
    stable = value(found, "gateway_rollout_requests_total", model=MODEL, state="stable")
    assert canary == reached[_host(servers["2"])]
    assert stable == reached[_host(servers["1"])]
    assert canary + stable == 40
    count = value(
        found, "gateway_rollout_request_duration_seconds_count", model=MODEL, state="canary"
    )
    assert count == canary


async def test_gate_rule9_server_errors_are_counted_on_the_side_that_gave_them(
    gateway, servers
) -> None:
    client = await gateway(FakeRoutes([_route(servers, {"2": 100, "1": 0}, "2")]))

    await _chats(client, 3, fake="500")
    await _chats(client, 2)

    found = await scrape(client)
    assert value(found, "gateway_rollout_server_errors_total", model=MODEL, state="canary") == 3
    assert value(found, "gateway_rollout_requests_total", model=MODEL, state="canary") == 5
    assert value(found, "gateway_rollout_server_errors_total", model=MODEL, state="stable") in (
        None,
        0,
    )


async def test_gate_rule9_nothing_is_counted_without_a_canary(gateway, servers) -> None:
    client = await gateway(FakeRoutes([_route(servers, {"2": 50, "1": 50}, None)]))

    await _chats(client, 10)

    found = await scrape(client)
    assert [s for s in found if s.name.startswith("gateway_rollout_") and s.value] == []


# ---- rule 10: the canary version comes from the control plane's route list ----


async def test_gate_rule10_the_canary_is_read_from_the_routes(gateway, servers) -> None:
    def control_plane(request: httpx.Request) -> httpx.Response:
        ready = [{"version": v, "url": u} for v, u in servers.items()]
        row = {
            "model": MODEL,
            "state": "ready",
            "ready": ready,
            "split": {"2": 100, "1": 0},
            "canary": "2",
        }
        return httpx.Response(200, json={"data": [row]})

    loader = controlplane_route_loader(
        "http://cp", ROUTES_TOKEN, transport=httpx.MockTransport(control_plane)
    )
    client = await gateway(loader)

    await _chats(client, 4)

    found = await scrape(client)
    assert value(found, "gateway_rollout_requests_total", model=MODEL, state="canary") == 4


# ---- rule 20: labels are model and state only; nothing else changes ----


async def test_gate_rule20_rollout_metrics_have_only_model_and_state_labels(
    gateway, servers
) -> None:
    client = await gateway(FakeRoutes([_route(servers, {"2": 50, "1": 50}, "2")]))
    await _chats(client, 10)

    found = await scrape(client)

    rollout = [s for s in found if s.name.startswith("gateway_rollout_")]
    assert rollout
    for sample in rollout:
        labels = set(sample.labels) - {"le"}
        assert labels == {"model", "state"}, sample
        assert sample.labels["state"] in ("stable", "canary")
    others = [s for s in found if not s.name.startswith("gateway_rollout_")]
    for sample in others:
        assert set(sample.labels) - {"le"} <= {"team", "model"}, sample
    text = (await client.get("/metrics", headers=metrics_auth())).text
    assert 'version="' not in text


# ---- rule 14 (amended): finer buckets for the rollout durations only ----


def _bounds(found: list, name: str) -> list[float]:
    return sorted({float(s.labels["le"]) for s in found if s.name == name})


async def test_gate_rule14_rollout_durations_have_finer_buckets_than_the_step4_histogram(
    gateway, servers
) -> None:
    client = await gateway(FakeRoutes([_route(servers, {"2": 50, "1": 50}, "2")]))
    await _chats(client, 10)

    found = await scrape(client)

    rollout = _bounds(found, "gateway_rollout_request_duration_seconds_bucket")
    assert rollout == [
        0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1, 2.5, 5, 10, 30, 60, 120, float("inf")
    ]  # fmt: skip
    step4 = _bounds(found, "gateway_request_duration_seconds_bucket")
    assert step4 == [0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, float("inf")]
