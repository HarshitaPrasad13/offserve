"""Reads the list of deployed models from the control plane's internal routes endpoint."""

import httpx

from gateway.features.routing.models import ModelRoute, ReadyCopy
from gateway.features.routing.service import RouteLoader

ROUTES_PATH = "/internal/routes"
TIMEOUT_SECONDS = 2.0


def controlplane_route_loader(
    controlplane_url: str, transport: httpx.AsyncBaseTransport | None = None
) -> RouteLoader:
    async def load() -> list[ModelRoute]:
        async with httpx.AsyncClient(
            base_url=controlplane_url, timeout=TIMEOUT_SECONDS, transport=transport
        ) as client:
            response = await client.get(ROUTES_PATH)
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
