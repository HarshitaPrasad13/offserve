"""Phase 5 step 6 rule 16: the gateway reads its route list from the control plane over HTTPS,
trusting only the CA in its settings and checking the name.

Each test name says which approved step 6 rule it checks. The control plane here is a real
local HTTPS server with a throwaway CA (tests/tls_helpers.py).
"""

import contextlib
import json

import httpx
import pytest

from fakes.keys import MODEL, auth, fake_key_loader
from fakes.tokens import ROUTES_TOKEN
from gateway.core.config import Settings
from gateway.main import create_app
from tls_helpers import TlsServer, make_ca, make_cert

ROUTES = {
    "data": [
        {"model": MODEL, "state": "ready", "ready": [{"version": "1", "url": "http://m:8080"}]}
    ]
}


@pytest.fixture
def pki(tmp_path):
    ca = make_ca(tmp_path, "ca")
    return {
        "ca": ca,
        "other_ca": make_ca(tmp_path, "other-ca"),
        "good": make_cert(tmp_path, ca, "DNS:localhost,IP:127.0.0.1", "good"),
        "wrong_name": make_cert(tmp_path, ca, "DNS:somewhere-else", "wrong-name"),
    }


async def _models_seen(cert, ca_file) -> tuple[int, list[str], list]:
    """Starts a gateway against an HTTPS control plane; returns the status and models of
    /v1/models, and the requests the control plane got."""
    pages = {"/internal/routes": (200, "application/json", json.dumps(ROUTES))}
    with TlsServer(cert, pages) as server:
        settings = Settings(
            controlplane_url=server.url, ca_file=str(ca_file), routes_refresh_seconds=3600
        )
        app = create_app(settings=settings, key_loader=fake_key_loader)
        async with contextlib.AsyncExitStack() as stack:
            await stack.enter_async_context(app.router.lifespan_context(app))
            client = await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw")
            )
            response = await client.get("/v1/models", headers=auth())
    listed = response.json().get("data", [])
    return response.status_code, [m["id"] for m in listed], server.seen


async def test_step6_rule16_the_route_list_is_read_over_https_with_the_ca(pki) -> None:
    status, models, seen = await _models_seen(pki["good"], pki["ca"][1])

    assert (status, models) == (200, [MODEL])
    assert seen[0][2]["Authorization"] == f"Bearer {ROUTES_TOKEN}"


@pytest.mark.parametrize("problem", ["another CA", "a wrong name"])
async def test_step6_rule16_an_untrusted_control_plane_gets_no_request(pki, problem) -> None:
    cert = pki["wrong_name"] if problem == "a wrong name" else pki["good"]
    ca_file = pki["other_ca"][1] if problem == "another CA" else pki["ca"][1]

    status, models, seen = await _models_seen(cert, ca_file)

    assert (status, models) == (503, [])  # no model list yet, as when it is unreachable
    assert seen == []  # the routes token was never sent


def test_step6_rule16_the_ca_file_setting_comes_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("GATEWAY_CA_FILE", "/etc/offserve/certs/ca.crt")

    assert Settings().ca_file == "/etc/offserve/certs/ca.crt"
