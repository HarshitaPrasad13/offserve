"""Asking a model server whether it is ready to answer (rule 37)."""

from collections.abc import Awaitable, Callable

import httpx

HealthProbe = Callable[[str], Awaitable[bool]]
PROBE_TIMEOUT_SECONDS = 2.0


def http_health_probe(client: httpx.AsyncClient) -> HealthProbe:
    async def probe(url: str) -> bool:
        try:
            response = await client.get(url, timeout=PROBE_TIMEOUT_SECONDS)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    return probe
