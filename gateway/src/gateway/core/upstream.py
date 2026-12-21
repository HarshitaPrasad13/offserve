"""The one shared httpx client that talks to model servers, and how its failures map to API
errors. It has no base URL: each request goes to the copy the balancer picked."""

import httpx

from gateway.core.config import Settings
from gateway.core.errors import ApiError


def create_upstream_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    timeout = httpx.Timeout(
        connect=settings.connect_timeout, read=settings.read_timeout, write=30, pool=5
    )
    return httpx.AsyncClient(timeout=timeout, transport=transport)


def upstream_error(exc: Exception) -> ApiError:
    """Translate an httpx failure into the gateway's error."""
    if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
        return ApiError(503, "upstream_unavailable", "model server is unavailable")
    if isinstance(exc, httpx.TimeoutException):
        return ApiError(504, "upstream_timeout", "model server timed out")
    return ApiError(502, "upstream_error", "model server error")
