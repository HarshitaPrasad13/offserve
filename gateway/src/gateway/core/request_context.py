"""Request ID + one access-log line per request, as a plain ASGI middleware."""

import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from gateway.core.errors import error_body

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
access_log = logging.getLogger("gateway.access")
log = logging.getLogger("gateway")
# Prometheus scrapes these every 15 s; an access line each would flood the log.
NO_ACCESS_LOG = frozenset({"/metrics"})


@dataclass
class RequestContext:
    request_id: str
    started: float = field(default_factory=time.monotonic)
    status: int | None = None
    team: str | None = None
    key_prefix: str | None = None
    model: str | None = None
    stream: bool | None = None
    ttft_ms: float | None = None
    # time.monotonic() of the first and last streamed content chunk (not a usage-only chunk).
    first_chunk_at: float | None = None
    last_chunk_at: float | None = None
    # True once the model server's stream ended normally (not broken, not abandoned).
    stream_finished: bool = False
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    error_code: str | None = None
    # During a rollout: "stable" or "canary", the side that answered (Phase 4 step 5).
    rollout_side: str | None = None
    # Called with each gap (seconds) between two streamed content chunks, as they are passed on.
    # The metrics middleware sets it; the chat code never touches metrics itself.
    on_chunk_gap: Callable[[float], None] | None = None
    # How many times the request was sent again after the model server dropped it before
    # answering (at most 1). Counted in gateway_upstream_retries_total.
    upstream_retries: int = 0

    def set_usage(self, usage: object) -> None:
        if isinstance(usage, dict):
            self.prompt_tokens = usage.get("prompt_tokens")
            self.completion_tokens = usage.get("completion_tokens")

    def ms_since_start(self) -> float:
        return round((time.monotonic() - self.started) * 1000, 1)


def get_context(request: Request) -> RequestContext:
    return request.state.ctx


def _incoming_request_id(scope: Scope) -> str | None:
    for name, value in scope["headers"]:
        if name == b"x-request-id":
            candidate = value.decode("latin-1")
            return candidate if REQUEST_ID_RE.match(candidate) else None
    return None


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        ctx = RequestContext(request_id=_incoming_request_id(scope) or uuid.uuid4().hex)
        scope.setdefault("state", {})["ctx"] = ctx
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                ctx.status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", ctx.request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception("unhandled error", extra={"fields": {"request_id": ctx.request_id}})
            ctx.error_code = ctx.error_code or "internal_error"
            if not response_started:
                await self._send_500(send_with_id)
        finally:
            if scope["path"] not in NO_ACCESS_LOG:
                self._log_access(scope, ctx)

    @staticmethod
    async def _send_500(send: Send) -> None:
        body = json.dumps(error_body(500, "internal_error", "internal server error")).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 500,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _log_access(scope: Scope, ctx: RequestContext) -> None:
        fields = {
            "request_id": ctx.request_id,
            "method": scope["method"],
            "path": scope["path"],
            "status": ctx.status,
            "team": ctx.team,
            "key_prefix": ctx.key_prefix,
            "model": ctx.model,
            "stream": ctx.stream,
            "duration_ms": ctx.ms_since_start(),
            "ttft_ms": ctx.ttft_ms,
            "prompt_tokens": ctx.prompt_tokens,
            "completion_tokens": ctx.completion_tokens,
            "error_code": ctx.error_code,
        }
        access_log.info("request", extra={"fields": fields})
