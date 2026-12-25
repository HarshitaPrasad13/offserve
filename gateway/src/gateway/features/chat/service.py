"""Forwarding chat requests to a model server, for both normal and streamed (SSE) responses."""

import json
import logging
import time
from collections.abc import AsyncIterator

import httpx
from fastapi import Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.types import Receive, Scope, Send

from gateway.core.errors import ApiError, error_body
from gateway.core.request_context import RequestContext
from gateway.core.upstream import upstream_error
from gateway.features.routing.service import Lease

log = logging.getLogger("gateway.chat")

CHAT_PATH = "/v1/chat/completions"


async def forward_chat(
    client: httpx.AsyncClient, lease: Lease, body: dict, stream: bool, ctx: RequestContext
) -> Response:
    """Send the request to the leased copy. The lease is released when the answer is done:
    at once for errors and normal answers, at the end of the stream for streamed ones."""
    try:
        return await _forward(client, lease, body, stream, ctx)
    except BaseException:
        lease.release()
        raise


# Sending failed before any byte of an answer came back, so the model server cannot have sent
# anything yet: safe to send once more (bug fix "502 after a streamed answer", rule 3). Never
# timeouts: the server may still be working on the request (rule 4).
RETRYABLE = (httpx.ConnectError, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)
# httpcore's own words when the connection closed before the first byte of an answer. Other
# RemoteProtocolErrors mean the server did send something (a broken status line or headers).
NO_RESPONSE = "Server disconnected without sending a response"


def _retryable(exc: httpx.HTTPError) -> bool:
    if isinstance(exc, httpx.RemoteProtocolError):
        return str(exc).startswith(NO_RESPONSE)
    return isinstance(exc, RETRYABLE)


def log_failure(ctx: RequestContext, exc: Exception, stage: str, retried: bool) -> None:
    """One warning per failed attempt (rule 6): the error's type, never its message text, and
    never the prompt, the answer or the key."""
    log.warning(
        "upstream request failed",
        extra={
            "fields": {
                "request_id": ctx.request_id,
                "model": ctx.model,
                "error": type(exc).__name__,
                "stage": stage,
                "retried": retried,
            }
        },
    )


async def _send(
    client: httpx.AsyncClient, lease: Lease, body: dict, stream: bool, ctx: RequestContext
) -> httpx.Response:
    """Sends the request and returns once the answer's status and headers are in.

    llama.cpp answers a stream with `Keep-Alive`, then closes the connection right after it.
    A pooled connection reused for the next chat then fails with "Server disconnected without
    sending a response". So streamed chats ask for `Connection: close` (rule 2), and a request
    that failed before any answer came back is sent once more, to the same copy (rules 3-5).
    """
    headers = {"X-Request-ID": ctx.request_id}
    if stream:
        headers["Connection"] = "close"
    for attempt in (1, 2):
        request = client.build_request(
            "POST", lease.copy.url + CHAT_PATH, json=body, headers=headers
        )
        try:
            return await client.send(request, stream=True)
        except httpx.HTTPError as exc:
            retry = attempt == 1 and _retryable(exc)
            log_failure(ctx, exc, "before_response", retried=retry)
            if not retry:
                raise upstream_error(exc) from exc
            ctx.upstream_retries += 1
    raise AssertionError("unreachable")


async def _forward(
    client: httpx.AsyncClient, lease: Lease, body: dict, stream: bool, ctx: RequestContext
) -> Response:
    wants_usage = False
    if stream:
        options = body.get("stream_options")
        options = options if isinstance(options, dict) else {}
        wants_usage = bool(options.get("include_usage"))
        body["stream_options"] = {**options, "include_usage": True}

    upstream = await _send(client, lease, body, stream, ctx)

    if stream and upstream.status_code == 200:
        return UpstreamStreamResponse(upstream, relay_events(upstream, ctx, wants_usage), lease)

    try:
        content = await upstream.aread()
    except httpx.HTTPError as exc:
        log_failure(ctx, exc, "during_stream", retried=False)
        raise upstream_error(exc) from exc
    finally:
        await upstream.aclose()
        lease.release()

    if 400 <= upstream.status_code < 500:
        return rejected_response(upstream.status_code, content, ctx)
    if not 200 <= upstream.status_code < 300:
        raise ApiError(502, "upstream_error", "model server error")

    try:
        data = json.loads(content)
    except ValueError:
        raise ApiError(502, "upstream_error", "model server sent an invalid response") from None
    if isinstance(data, dict):
        ctx.set_usage(data.get("usage"))
    return Response(content, status_code=upstream.status_code, media_type="application/json")


def rejected_response(status: int, content: bytes, ctx: RequestContext) -> JSONResponse:
    """The model server said 4xx: pass its OpenAI-style error through, or wrap what it sent."""
    ctx.error_code = "invalid_request"
    try:
        data = json.loads(content)
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return JSONResponse(data, status_code=status)
    message = data.get("message") if isinstance(data, dict) else None
    if not isinstance(message, str):
        message = f"model server rejected the request (status {status})"
    return JSONResponse(error_body(status, "invalid_request", message), status_code=status)


async def relay_events(
    upstream: httpx.Response, ctx: RequestContext, wants_usage: bool
) -> AsyncIterator[str]:
    try:
        async for line in upstream.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data != "[DONE]":
                if ctx.ttft_ms is None:
                    ctx.ttft_ms = ctx.ms_since_start()
                usage_only = _record_usage(data, ctx)
                if not usage_only:
                    now = time.monotonic()
                    if ctx.last_chunk_at is not None and ctx.on_chunk_gap is not None:
                        ctx.on_chunk_gap(now - ctx.last_chunk_at)
                    ctx.last_chunk_at = now
                    if ctx.first_chunk_at is None:
                        ctx.first_chunk_at = now
                elif not wants_usage:
                    continue
            yield f"data: {data}\n\n"
        ctx.stream_finished = True
    except Exception as exc:
        err = upstream_error(exc)
        ctx.error_code = err.code
        log_failure(ctx, exc, "during_stream", retried=False)
        yield f"data: {json.dumps(error_body(err.status, err.code, err.message))}\n\n"


def _record_usage(data: str, ctx: RequestContext) -> bool:
    """Record usage if this chunk has it. Returns True for a usage-only chunk."""
    try:
        chunk = json.loads(data)
    except ValueError:
        return False
    if not isinstance(chunk, dict) or not chunk.get("usage"):
        return False
    ctx.set_usage(chunk["usage"])
    return not chunk.get("choices")


class UpstreamStreamResponse(StreamingResponse):
    """A StreamingResponse that always closes the model server's response, even if the client
    hangs up, and only then counts the request as finished.

    Closing it drops the connection to the model server, which makes it stop generating.
    """

    def __init__(self, upstream: httpx.Response, content: AsyncIterator[str], lease: Lease) -> None:
        super().__init__(
            content, media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )
        self.upstream = upstream
        self.lease = lease

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.upstream.aclose()
            self.lease.release()
