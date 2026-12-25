from fastapi import APIRouter, Depends, Request, Response

from gateway.core.errors import ApiError
from gateway.core.request_context import get_context
from gateway.features.auth.dependencies import require_key
from gateway.features.auth.models import KeyRecord
from gateway.features.chat.schemas import parse_chat_request
from gateway.features.chat.service import forward_chat
from gateway.features.routing.dependencies import ready_route

router = APIRouter()


async def read_body(request: Request, limit: int) -> bytes:
    """Read the body, giving up with 413 as soon as it passes the limit."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise ApiError(413, "request_too_large", f"request body is larger than {limit} bytes")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise ApiError(413, "request_too_large", f"request body is larger than {limit} bytes")
    return bytes(body)


@router.post("/v1/chat/completions")
async def chat_completions(request: Request, key: KeyRecord = Depends(require_key)) -> Response:
    state = request.app.state
    settings = state.settings
    ctx = get_context(request)

    raw = await read_body(request, settings.max_body_bytes)
    body, chat = parse_chat_request(raw, settings)
    ctx.model = chat.model
    ctx.stream = chat.stream

    route = ready_route(request, chat.model, key)

    retry_after = state.rate_limiter.check(
        key.team, key.rate_limit_burst, key.rate_limit_per_second
    )
    if retry_after:
        raise ApiError(
            429,
            "rate_limit_exceeded",
            "rate limit exceeded for your team, retry later",
            headers={"Retry-After": str(retry_after)},
        )

    lease = state.balancer.acquire(route)
    if route.canary is not None:
        ctx.rollout_side = "canary" if lease.copy.version == route.canary else "stable"
    return await forward_chat(state.upstream, lease, body, chat.stream, ctx)
