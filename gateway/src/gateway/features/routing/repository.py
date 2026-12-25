"""Reads the list of deployed models from the control plane's internal routes endpoint, with
ROUTES_TOKEN (Phase 5 step 3 rule 5), over HTTPS trusting only the local CA (step 6 rule 16)."""

import ssl

import httpx

from gateway.features.routing.models import ModelRoute, ReadyCopy
from gateway.features.routing.service import RouteLoader, RoutesRefused

ROUTES_PATH = "/internal/routes"
TIMEOUT_SECONDS = 2.0


def controlplane_route_loader(
    controlplane_url: str,
    token: str,
    transport: httpx.AsyncBaseTransport | None = None,
    ca_file: str = "",
) -> RouteLoader:
    headers = {"Authorization": f"Bearer {token}"}
    # With a CA file, only certificates it signed are trusted (and the name is checked);
    # without one, the system's trust store. Checks are never turned off.
    verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=ca_file) if ca_file else True

    async def load() -> list[ModelRoute]:
        async with httpx.AsyncClient(
            base_url=controlplane_url, timeout=TIMEOUT_SECONDS, transport=transport, verify=verify
        ) as client:
            response = await client.get(ROUTES_PATH, headers=headers)
            if response.status_code in (401, 403):
                raise RoutesRefused()
            response.raise_for_status()
            rows = response.json()["data"]
        return [
            ModelRoute(
                model=row["model"],
                state=row["state"],
                ready=tuple(ReadyCopy(version=c["version"], url=c["url"]) for c in row["ready"]),
                split=row.get("split"),
                canary=row.get("canary"),
            )
            for row in rows
        ]

    return load
