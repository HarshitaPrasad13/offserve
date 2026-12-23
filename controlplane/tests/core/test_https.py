"""Phase 5 step 6 rule 16: the control plane reads the gateway's /metrics (for rollouts) over
HTTPS, trusting only the CA in its settings and checking the name.

Each test name says which approved step 6 rule it checks. The gateway here is a real local
HTTPS server with a throwaway CA (tests/tls_helpers.py).
"""

import httpx
import pytest

from controlplane.core.tls import verify_with
from controlplane.features.rollouts.gateway_metrics import http_gateway_metrics
from tls_helpers import TlsServer, make_ca, make_cert

TOKEN = "metrics-token-" + "m" * 32
PAGE = "# TYPE gateway_requests_total counter\n"


@pytest.fixture
def pki(tmp_path):
    ca = make_ca(tmp_path, "ca")
    return {
        "ca": ca,
        "other_ca": make_ca(tmp_path, "other-ca"),
        "good": make_cert(tmp_path, ca, "DNS:localhost,IP:127.0.0.1", "good"),
        "wrong_name": make_cert(tmp_path, ca, "DNS:somewhere-else", "wrong-name"),
    }


async def _read(cert, ca_file):
    with TlsServer(cert, {"/metrics": (200, "text/plain", PAGE)}) as server:
        async with httpx.AsyncClient(verify=verify_with(str(ca_file))) as client:
            counts = await http_gateway_metrics(client, server.url, TOKEN)("qwen3")
    return counts, server.seen


async def test_step6_rule16_rollout_numbers_are_read_over_https_with_the_ca(pki) -> None:
    counts, seen = await _read(pki["good"], pki["ca"][1])

    assert counts is not None
    assert seen[0][2]["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize("problem", ["another CA", "a wrong name"])
async def test_step6_rule16_an_untrusted_gateway_gets_no_token(pki, problem) -> None:
    cert = pki["wrong_name"] if problem == "a wrong name" else pki["good"]
    ca_file = pki["other_ca"][1] if problem == "another CA" else pki["ca"][1]

    counts, seen = await _read(cert, ca_file)

    assert counts is None  # unreadable, as when the gateway is down
    assert seen == []


def test_step6_rule16_the_ca_file_setting_comes_from_the_environment(monkeypatch) -> None:
    from controlplane.core.config import Settings

    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    for name in ("ADMIN", "ROUTES", "METRICS"):
        monkeypatch.setenv(f"CONTROLPLANE_{name}_TOKEN", name.lower() + "-token-" + "x" * 32)
    monkeypatch.setenv("CONTROLPLANE_CA_FILE", "/etc/offserve/certs/ca.crt")

    assert Settings().ca_file == "/etc/offserve/certs/ca.crt"
