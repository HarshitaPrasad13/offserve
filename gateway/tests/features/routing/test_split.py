"""Phase 4 step 3: traffic split, gateway side. Each test name starts with the number of the
approved split rule it checks. Each fake model server runs on its own port, so the port a chat
reached tells which version (copy) answered it."""

import asyncio
import contextlib
import random
from collections import Counter

import httpx
import pytest

from fakes import fake_vllm
from fakes.keys import MODEL, auth
from fakes.routes import FakeRoutes
from fakes.tokens import ROUTES_TOKEN, metrics_auth
from gateway.features.auth.models import KeyRecord
from gateway.features.auth.service import hash_key
from gateway.features.routing.models import ModelRoute, ReadyCopy
from gateway.features.routing.repository import controlplane_route_loader
from gateway.main import create_app
from support import CHAT, ServerThread, chat_body, stream_body

BIG_KEY = "sk-os-big-limit-test-key-33333333333333333"


async def _big_limit_keys() -> list[KeyRecord]:
    """A key whose rate limit never gets in the way of a thousand chats."""
    return [KeyRecord(hash_key(BIG_KEY), BIG_KEY[:12], "big", ("*",), 100_000, 100_000.0)]


@pytest.fixture(scope="module")
def servers():
    """Three fake model servers on three ports: a, b and c."""
    with ServerThread(fake_vllm.app) as a, ServerThread(fake_vllm.app) as b:
        with ServerThread(fake_vllm.app) as c:
            yield {"a": a.url, "b": b.url, "c": c.url}


def _host(url: str) -> str:
    return httpx.URL(url).netloc.decode()


def _reached(servers: dict[str, str]) -> Counter:
    """How many chats each fake server (a, b, c) received so far."""
    by_host = {_host(url): name for name, url in servers.items()}
    return Counter(by_host[call["host"]] for call in fake_vllm.calls)


def _route(copies: list[tuple[str, str]], split: dict[str, int] | None) -> ModelRoute:
    return ModelRoute(MODEL, "ready", tuple(ReadyCopy(v, url) for v, url in copies), split)


@pytest.fixture
async def gateway():
    """A gateway behind an in-process client, with the big-limit key and given routes."""
    async with contextlib.AsyncExitStack() as stack:

        async def make(route_loader, **settings) -> httpx.AsyncClient:
            from gateway.core.config import Settings

            app = create_app(
                settings=Settings(**settings),
                key_loader=_big_limit_keys,
                route_loader=route_loader,
            )
            await stack.enter_async_context(app.router.lifespan_context(app))
            transport = httpx.ASGITransport(app=app)
            return await stack.enter_async_context(
                httpx.AsyncClient(transport=transport, base_url="http://gateway")
            )

        yield make


async def _chats(client: httpx.AsyncClient, count: int) -> list[int]:
    codes = []
    for _ in range(count):
        response = await client.post(CHAT, headers=auth(BIG_KEY), json=chat_body())
        codes.append(response.status_code)
    return codes


# ---- rule 7: chats follow the split ----


async def test_split_rule7_a_thousand_chats_at_10_90_give_version_2_between_7_and_13_percent(
    gateway, servers
) -> None:
    random.seed(20261222)
    routes = FakeRoutes([_route([("1", servers["a"]), ("2", servers["b"])], {"2": 10, "1": 90})])
    client = await gateway(routes)

    codes = await _chats(client, 1000)

    reached = _reached(servers)
    assert codes == [200] * 1000
    assert reached["a"] + reached["b"] == 1000
    assert 70 <= reached["b"] <= 130, reached


async def test_split_rule7_a_new_split_from_the_control_plane_is_followed_after_a_refresh(
    gateway, servers
) -> None:
    """Uses the real route loader, reading the JSON the control plane sends."""
    answer = {"split": {"2": 0, "1": 100}}

    def control_plane(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/routes"
        ready = [{"version": "1", "url": servers["a"]}, {"version": "2", "url": servers["b"]}]
        row = {"model": MODEL, "state": "ready", "ready": ready, "split": answer["split"]}
        return httpx.Response(200, json={"data": [row]})

    loader = controlplane_route_loader(
        "http://cp", ROUTES_TOKEN, transport=httpx.MockTransport(control_plane)
    )
    client = await gateway(loader, routes_refresh_seconds=0.05)
    before = await _chats(client, 20)
    reached_before = _reached(servers)

    answer["split"] = {"2": 100, "1": 0}
    await asyncio.sleep(0.3)
    fake_vllm.calls.clear()
    after = await _chats(client, 20)

    assert before == after == [200] * 20
    assert reached_before == Counter({"a": 20})
    assert _reached(servers) == Counter({"b": 20})


# ---- rule 8: inside the chosen version, the least busy copy ----


async def test_split_rule8_within_the_chosen_version_the_least_busy_copy_answers(
    make_settings, servers
) -> None:
    # Version 1 has two copies (a and b) and all the traffic; version 2 (c) has none.
    routes = FakeRoutes(
        [
            _route(
                [("1", servers["a"]), ("1", servers["b"]), ("2", servers["c"])], {"1": 100, "2": 0}
            )
        ]
    )
    app = create_app(settings=make_settings(), key_loader=_big_limit_keys, route_loader=routes)
    with ServerThread(app) as running:
        async with httpx.AsyncClient(base_url=running.url, timeout=30) as http:
            body = stream_body(fake="slow_stream")
            async with http.stream("POST", CHAT, headers=auth(BIG_KEY), json=body) as streaming:
                chunks = streaming.aiter_bytes()  # kept: dropping it closes the stream
                await anext(chunks)  # a long answer is running on one copy
                busy = fake_vllm.calls[-1]["host"]
                for _ in range(3):
                    response = await http.post(CHAT, headers=auth(BIG_KEY), json=chat_body())
                    assert response.status_code == 200
                others = [c["host"] for c in fake_vllm.calls[1:]]

    idle = _host(servers["b"]) if busy == _host(servers["a"]) else _host(servers["a"])
    assert busy in (_host(servers["a"]), _host(servers["b"]))
    assert others == [idle] * 3


# ---- rule 9: a version in the split with no ready copy gives its share to the other ----


@pytest.mark.parametrize(
    ("split", "ready_version"),
    [
        ({"2": 10, "1": 90}, "1"),  # the small share is down
        ({"2": 10, "1": 90}, "2"),  # the big share is down
        ({"2": 0, "1": 100}, "2"),  # the 100 % version is down: the 0 % one takes it all
    ],
)
async def test_split_rule9_a_version_that_is_down_gives_its_share_to_the_other(
    gateway, servers, split, ready_version
) -> None:
    url = servers["a"] if ready_version == "1" else servers["b"]
    client = await gateway(FakeRoutes([_route([(ready_version, url)], split)]))

    codes = await _chats(client, 30)

    assert codes == [200] * 30
    assert sum(_reached(servers).values()) == 30
    assert _reached(servers)["a" if ready_version == "1" else "b"] == 30


# ---- rule 10: other ready versions get nothing while a split is set ----


async def test_split_rule10_a_ready_version_outside_the_split_gets_no_chats(
    gateway, servers
) -> None:
    random.seed(7)
    copies = [("1", servers["a"]), ("2", servers["b"]), ("3", servers["c"])]
    client = await gateway(FakeRoutes([_route(copies, {"2": 50, "1": 50})]))

    codes = await _chats(client, 100)

    reached = _reached(servers)
    assert codes == [200] * 100
    assert reached["c"] == 0
    assert reached["a"] > 0 and reached["b"] > 0


# ---- rule 11: no split, no change: the least busy ready copy of any version ----


async def test_split_rule11_without_a_split_the_least_busy_version_answers(
    make_settings, servers
) -> None:
    routes = FakeRoutes([_route([("1", servers["a"]), ("2", servers["b"])], None)])
    app = create_app(settings=make_settings(), key_loader=_big_limit_keys, route_loader=routes)
    with ServerThread(app) as running:
        async with httpx.AsyncClient(base_url=running.url, timeout=30) as http:
            body = stream_body(fake="slow_stream")
            async with http.stream("POST", CHAT, headers=auth(BIG_KEY), json=body) as streaming:
                chunks = streaming.aiter_bytes()  # kept: dropping it closes the stream
                await anext(chunks)
                busy = fake_vllm.calls[-1]["host"]
                for _ in range(3):
                    response = await http.post(CHAT, headers=auth(BIG_KEY), json=chat_body())
                    assert response.status_code == 200
                others = [c["host"] for c in fake_vllm.calls[1:]]

    assert busy == _host(servers["a"])
    assert others == [_host(servers["b"])] * 3


# ---- rule 15: the gateway keeps the last good split while the control plane is down ----


async def test_split_rule15_the_last_split_is_kept_while_the_control_plane_is_down(
    gateway, servers
) -> None:
    routes = FakeRoutes([_route([("1", servers["a"]), ("2", servers["b"])], {"2": 100, "1": 0})])
    client = await gateway(routes, routes_refresh_seconds=0.05)
    routes.fail = True
    await asyncio.sleep(0.3)

    codes = await _chats(client, 20)

    assert codes == [200] * 20
    assert _reached(servers) == Counter({"b": 20})


# ---- rule 18: no new metrics, no version label ----


async def test_split_rule18_metrics_have_no_version_label(gateway, servers) -> None:
    routes = FakeRoutes([_route([("1", servers["a"]), ("2", servers["b"])], {"2": 50, "1": 50})])
    client = await gateway(routes)
    await _chats(client, 10)

    text = (await client.get("/metrics", headers=metrics_auth())).text

    assert "version=" not in text
    assert "split" not in text
