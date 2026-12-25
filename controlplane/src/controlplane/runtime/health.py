"""Asking a model server whether it is ready to answer (rule 37), and how busy it is (Phase 4
drain rule 5)."""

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


BusyProbe = Callable[[str, tuple[str, ...]], Awaitable[int | None]]


def http_busy_probe(client: httpx.AsyncClient) -> BusyProbe:
    """How many requests a model server is working on (running plus queued), read from its
    Prometheus metrics page: the sum of `metric_names`. None if the server does not say: no
    answer, no metrics page, or none of the names on it."""

    async def probe(url: str, metric_names: tuple[str, ...]) -> int | None:
        try:
            response = await client.get(url, timeout=PROBE_TIMEOUT_SECONDS)
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        return _sum_of(response.text, frozenset(metric_names))

    return probe


def _sum_of(page: str, names: frozenset[str]) -> int | None:
    total, found = 0.0, False
    for line in page.splitlines():
        if not line or line.startswith("#"):
            continue
        name = line.split("{", 1)[0].split(None, 1)[0]
        if name not in names:
            continue
        try:
            total += float(line.rsplit(None, 1)[-1])
        except ValueError:
            continue
        found = True
    return round(total) if found else None
