"""Phase 5 step 3: the gateway's side of the internal tokens.

Each test name starts with the approved step 3 rule it checks: rules 2 to 7 and 9 (plus rule 6's
addition, the "refused" warning). A small fake control plane runs on a real port, so the
gateway's own route loader is used, with the token from its settings.
"""

import contextlib
import json

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from fakes.keys import MODEL, auth, fake_key_loader
from fakes.tokens import METRICS_TOKEN, ROUTES_TOKEN, metrics_auth
from gateway.core.config import Settings
from gateway.features.routing.repository import controlplane_route_loader
from gateway.main import create_app
from support import BODY, CHAT, ServerThread

REFUSED = "control plane refused the routes token; using the last route list"
WRONG = METRICS_TOKEN[:-1] + "x"


class FakeControlPlane:
    """Answers GET /internal/routes with `status` and `rows`, and keeps each Authorization
    header it got."""

    def __init__(self) -> None:
        self.status = 200
        self.rows: list[dict] = []
        self.seen: list[str | None] = []
        self.app = FastAPI()

        @self.app.get("/internal/routes")
        async def routes(request: Request) -> JSONResponse:
            self.seen.append(request.headers.get("authorization"))
            if self.status != 200:
                return JSONResponse({"detail": "missing or wrong token"}, status_code=self.status)
            return JSONResponse({"data": self.rows})


@pytest.fixture(scope="module")
def control_plane_server():
    fake = FakeControlPlane()
    with ServerThread(fake.app) as server:
        yield fake, server.url


@pytest.fixture
def control_plane(control_plane_server, vllm_url) -> FakeControlPlane:
    fake, _ = control_plane_server
    fake.status = 200
    fake.rows = [{"model": MODEL, "state": "ready", "ready": [{"version": "1", "url": vllm_url}]}]
    fake.seen.clear()
    return fake


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def gateway(control_plane_server, capsys):
    """A gateway using its real route loader against the fake control plane. Returns
    (app, client). Made after capsys, so its log lines are captured."""
    _, url = control_plane_server
    async with contextlib.AsyncExitStack() as stack:

        async def make(clock=None) -> tuple[FastAPI, httpx.AsyncClient]:
            extra = {"clock": clock} if clock else {}
            app = create_app(
                settings=Settings(controlplane_url=url, routes_refresh_seconds=3600),
                key_loader=fake_key_loader,
                **extra,
            )
            await stack.enter_async_context(app.router.lifespan_context(app))
            client = await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw")
            )
            return app, client

        yield make


def endpoints(app: FastAPI) -> list[tuple[str, str]]:
    """Every (method, path) the app answers. FastAPI keeps each included router as one entry,
    so look inside those too."""
    found = []
    for route in app.routes:
        if hasattr(route, "effective_route_contexts"):
            found += [(m, c.path) for c in route.effective_route_contexts() for m in c.methods]
        else:
            found += [(m, route.path) for m in getattr(route, "methods", None) or ()]
    return sorted((method, path) for method, path in found if method != "HEAD")


def _log_lines(out: str) -> list[dict]:
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


# ---- rules 2 and 7: /metrics needs METRICS_TOKEN ----


async def test_step3_rule7_gateway_metrics_without_a_token_is_401(client) -> None:
    resp = await client.get("/metrics")

    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "missing or wrong token"
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_step3_rule7_the_metrics_token_opens_gateway_metrics(client) -> None:
    resp = await client.get("/metrics", headers=metrics_auth())

    assert resp.status_code == 200
    assert "# TYPE gateway_requests_total counter" in resp.text


async def test_step3_rule2_a_wrong_token_is_401_and_never_named(client) -> None:
    for headers in (
        metrics_auth(WRONG),
        metrics_auth(ROUTES_TOKEN),  # each token opens only its own page
        auth(),  # an API key is not the metrics token
        {"Authorization": METRICS_TOKEN},  # no "Bearer"
        {"Authorization": f"Basic {METRICS_TOKEN}"},
    ):
        resp = await client.get("/metrics", headers=headers)
        assert resp.status_code == 401, headers
        assert resp.json()["error"]["message"] == "missing or wrong token"
        assert METRICS_TOKEN not in resp.text and WRONG not in resp.text


# ---- rule 3: never a token in a log line ----


async def test_step3_rule3_no_token_in_the_gateway_logs(gateway, control_plane, capsys) -> None:
    app, client = await gateway()
    control_plane.status = 401
    await app.state.routes.refresh()
    await client.get("/metrics", headers=metrics_auth(WRONG))
    await client.get("/metrics", headers=metrics_auth())
    await client.post(CHAT, headers=auth(), json=BODY)

    out = capsys.readouterr().out
    assert REFUSED in out  # the logs were captured
    for token in (ROUTES_TOKEN, METRICS_TOKEN, WRONG):
        assert token not in out


# ---- rule 4: no start without both tokens ----


@pytest.mark.parametrize("name", ["GATEWAY_ROUTES_TOKEN", "GATEWAY_METRICS_TOKEN"])
def test_step3_rule4_the_gateway_refuses_to_start_without_a_token(monkeypatch, name) -> None:
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError):
        create_app(key_loader=fake_key_loader)


def test_step3_rule4_a_short_token_is_refused_without_echoing_it(monkeypatch) -> None:
    monkeypatch.setenv("GATEWAY_METRICS_TOKEN", "short-metrics-token")
    with pytest.raises(ValidationError) as exc_info:
        Settings()
    assert "short-metrics-token" not in str(exc_info.value)


# ---- rule 5: the gateway sends ROUTES_TOKEN when it asks for the route list ----


async def test_step3_rule5_the_gateway_sends_the_routes_token(gateway, control_plane) -> None:
    app, client = await gateway()
    await app.state.routes.refresh()

    assert control_plane.seen == [f"Bearer {ROUTES_TOKEN}"] * 2  # at start, then the refresh
    assert (await client.get("/v1/models", headers=auth())).json()["data"][0]["id"] == MODEL


async def test_step3_rule5_the_loader_sends_the_token_it_is_given() -> None:
    seen = []

    def control_plane(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"data": []})

    load = controlplane_route_loader(
        "http://cp", ROUTES_TOKEN, transport=httpx.MockTransport(control_plane)
    )
    assert await load() == []
    assert seen == [f"Bearer {ROUTES_TOKEN}"]


# ---- rule 6: a refused token keeps the last route list, with a warning once a minute ----


async def test_step3_rule6_a_refused_token_keeps_the_last_route_list(
    gateway, control_plane
) -> None:
    app, client = await gateway()
    control_plane.status = 401

    assert await app.state.routes.refresh() is False
    chat = await client.post(CHAT, headers=auth(), json=BODY)

    assert chat.status_code == 200, chat.text
    assert app.state.routes.lookup(MODEL) is not None


async def test_step3_rule6_the_refused_warning_is_logged_at_most_once_a_minute(
    gateway, control_plane, capsys
) -> None:
    clock = FakeClock()
    app, _ = await gateway(clock)
    capsys.readouterr()
    control_plane.status = 401

    for _ in range(30):  # one minute of refreshes every 2 s
        await app.state.routes.refresh()
        clock.now += 1.9
    first = [line for line in _log_lines(capsys.readouterr().out) if line["msg"] == REFUSED]
    clock.now += 10
    await app.state.routes.refresh()
    second = [line for line in _log_lines(capsys.readouterr().out) if line["msg"] == REFUSED]

    assert len(first) == 1
    assert first[0]["level"] == "warning"
    assert len(second) == 1


async def test_step3_rule6_other_refresh_failures_do_not_say_the_token_was_refused(
    gateway, control_plane, capsys
) -> None:
    app, _ = await gateway()
    capsys.readouterr()
    control_plane.status = 500

    assert await app.state.routes.refresh() is False

    assert REFUSED not in capsys.readouterr().out


# ---- rule 9: nothing else is open ----


async def test_step3_rule9_only_healthz_answers_the_gateway_without_any_token(client) -> None:
    app = client._transport.app
    checked = set()
    for method, path in endpoints(app):
        resp = await client.request(method, path)
        expected = 200 if path == "/healthz" else 401
        assert resp.status_code == expected, (method, path, resp.status_code)
        checked.add(f"{method} {path}")
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await client.get(path)).status_code == 404, path

    assert checked == {
        "GET /healthz",
        "GET /metrics",
        "GET /v1/models",
        "POST /v1/chat/completions",
    }
