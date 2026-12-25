"""The two internal tokens the tests' gateway is started with (Phase 5 step 3)."""

ROUTES_TOKEN = "test-routes-token-" + "r" * 32
METRICS_TOKEN = "test-metrics-token-" + "m" * 32


def metrics_auth(token: str = METRICS_TOKEN) -> dict[str, str]:
    """The header Prometheus sends when it reads /metrics."""
    return {"Authorization": f"Bearer {token}"}
