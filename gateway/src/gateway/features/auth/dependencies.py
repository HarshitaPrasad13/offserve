from fastapi import Request

from gateway.core.errors import ApiError
from gateway.core.request_context import get_context
from gateway.features.auth.models import KeyRecord
from gateway.features.auth.service import KeyCache


def require_key(request: Request) -> KeyRecord:
    """FastAPI dependency: resolve the bearer API key or fail with 401/503."""
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    key = key.strip()
    if scheme.lower() != "bearer" or not key:
        raise ApiError(401, "invalid_api_key", "missing or malformed Authorization header")

    cache: KeyCache = request.app.state.key_cache
    if not cache.loaded:
        raise ApiError(503, "auth_unavailable", "API keys are not loaded yet, try again shortly")

    record = cache.lookup(key)
    if record is None:
        raise ApiError(401, "invalid_api_key", "invalid API key")

    ctx = get_context(request)
    ctx.team = record.team
    ctx.key_prefix = record.prefix
    return record
