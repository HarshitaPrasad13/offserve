"""Phase 5 step 3: the control plane's side of the internal tokens.

Each test name starts with the approved step 3 rule it checks: rules 2 to 5, 7 to 9 and 13.
"""

import logging
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from controlplane.core.config import Settings
from controlplane.features.rollouts.gateway_metrics import http_gateway_metrics
from support import (
    METRICS_HEADERS,
    METRICS_TOKEN,
    ROUTES_HEADERS,
    ROUTES_TOKEN,
    SESSION_TOKEN,
    create_team,
)

WRONG = ROUTES_TOKEN[:-1] + "x"
# Open without any token (rule 9). /admin/init needs the admin token, /admin/login a password.
OPEN = {"GET /healthz", "POST /admin/login", "POST /admin/init"}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def anon(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """No token of any kind."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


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


def _refused(resp: httpx.Response) -> bool:
    return (
        resp.status_code == 401
        and resp.json() == {"detail": "missing or wrong token"}
        and resp.headers.get("www-authenticate") == "Bearer"
    )


# ---- rules 2 and 5: /internal/routes needs ROUTES_TOKEN ----


async def test_step3_rule5_routes_without_a_token_is_401(anon: AsyncClient) -> None:
    assert _refused(await anon.get("/internal/routes"))


async def test_step3_rule5_the_routes_token_opens_the_route_list(anon: AsyncClient) -> None:
    resp = await anon.get("/internal/routes", headers=ROUTES_HEADERS)

    assert resp.status_code == 200
    assert resp.json() == {"data": []}


async def test_step3_rule2_wrong_tokens_on_the_route_list_are_401(anon: AsyncClient) -> None:
    for headers in (
        bearer(WRONG),
        METRICS_HEADERS,  # each token opens only its own page
        bearer(SESSION_TOKEN),  # a logged-in admin is not the gateway
        {"Authorization": ROUTES_TOKEN},  # no "Bearer"
    ):
        resp = await anon.get("/internal/routes", headers=headers)
        assert _refused(resp), headers
        assert ROUTES_TOKEN not in resp.text and WRONG not in resp.text


# ---- rules 2 and 7: /metrics needs METRICS_TOKEN ----


async def test_step3_rule7_metrics_without_a_token_is_401(anon: AsyncClient) -> None:
    assert _refused(await anon.get("/metrics"))


async def test_step3_rule7_the_metrics_token_opens_metrics(anon: AsyncClient) -> None:
    resp = await anon.get("/metrics", headers=METRICS_HEADERS)

    assert resp.status_code == 200
    assert "controlplane_reconcile_errors_total" in resp.text


async def test_step3_rule2_wrong_tokens_on_metrics_are_401(anon: AsyncClient) -> None:
    for headers in (bearer(METRICS_TOKEN[:-1] + "x"), ROUTES_HEADERS, bearer(SESSION_TOKEN)):
        resp = await anon.get("/metrics", headers=headers)
        assert _refused(resp), headers
        assert METRICS_TOKEN not in resp.text


# ---- rule 3: never a token in a log line or an audit row ----


async def test_step3_rule3_no_token_in_logs_or_audit_rows(
    anon: AsyncClient, client: AsyncClient, engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for path in ("/internal/routes", "/metrics"):
        for headers in (ROUTES_HEADERS, METRICS_HEADERS, bearer(WRONG)):
            await anon.get(path, headers=headers)
    # A token used where a login is needed is refused, and not written down either.
    for token in (ROUTES_TOKEN, METRICS_TOKEN):
        await anon.post("/admin/teams", headers=bearer(token), json={"name": "t"})
    await create_team(client, "audited")  # so the audit log is not empty

    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT a::text FROM audit_log a"))).scalars().all()
    assert len(rows) == 1
    everything = caplog.text + "\n".join(rows)
    for token in (ROUTES_TOKEN, METRICS_TOKEN, WRONG):
        assert token not in everything


# ---- rule 4: no start without both tokens ----


@pytest.mark.parametrize("name", ["CONTROLPLANE_ROUTES_TOKEN", "CONTROLPLANE_METRICS_TOKEN"])
def test_step3_rule4_the_control_plane_refuses_to_start_without_a_token(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", ROUTES_TOKEN)
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", METRICS_TOKEN)
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError):
        Settings()


def test_step3_rule4_a_short_token_is_refused_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", "short-routes-token")
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", METRICS_TOKEN)
    with pytest.raises(ValidationError) as exc_info:
        Settings()
    assert "short-routes-token" not in str(exc_info.value)


# ---- rule 8: no API documentation pages ----


async def test_step3_rule8_docs_redoc_and_openapi_are_404(anon: AsyncClient) -> None:
    for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
        assert (await anon.get(path)).status_code == 404, path
        assert (await anon.get(path, headers=bearer(SESSION_TOKEN))).status_code == 404, path


# ---- rule 9: nothing else is open ----


async def test_step3_rule9_every_other_endpoint_needs_a_token(
    app: FastAPI, anon: AsyncClient
) -> None:
    checked = set()
    for method, route_path in endpoints(app):
        name = f"{method} {route_path}"
        path = route_path.replace("{", "").replace("}", "")  # e.g. /admin/models/name
        resp = await anon.request(method, path)
        checked.add(name)
        if name in OPEN:
            continue
        assert resp.status_code == 401, (name, resp.status_code, resp.text)

    assert OPEN <= checked
    assert {"GET /internal/routes", "GET /metrics", "POST /admin/keys"} <= checked
    assert len(checked) >= 35


# ---- rule 13: rollouts read the gateway's /metrics with METRICS_TOKEN ----

GATEWAY_PAGE = """\
# TYPE gateway_rollout_requests counter
gateway_rollout_requests_total{model="m",state="canary"} 3.0
gateway_rollout_requests_total{model="m",state="stable"} 7.0
"""


async def test_step3_rule13_rollouts_send_the_metrics_token_to_the_gateway() -> None:
    seen = []

    def gateway(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization")))
        return httpx.Response(200, text=GATEWAY_PAGE)

    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as http:
        read = http_gateway_metrics(http, "http://gateway:8000", METRICS_TOKEN)
        counts = await read("m")

    assert seen == [("/metrics", f"Bearer {METRICS_TOKEN}")]
    assert counts is not None
    assert (counts["canary"].requests, counts["stable"].requests) == (3.0, 7.0)


async def test_step3_rule13_a_refused_token_gives_no_numbers_and_no_token_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    def gateway(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "missing or wrong token"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as http:
        read = http_gateway_metrics(http, "http://gateway:8000", METRICS_TOKEN)
        counts = await read("m")

    assert counts is None  # Phase 4 rule 18: neither advance nor roll back on numbers
    assert "gateway metrics unreadable" in caplog.text
    assert METRICS_TOKEN not in caplog.text
