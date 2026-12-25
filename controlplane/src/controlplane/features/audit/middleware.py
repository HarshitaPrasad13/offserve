"""Writes the audit entry of a changing /admin request that did not commit it with its action:
one that failed, was refused, or changed nothing. It holds the (small) answer back until the
entry is written, so the entry exists before the client gets the answer."""

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from controlplane.core.audit import SCOPE_KEY, result_for, write_now


class AuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] == "GET"
            or not scope["path"].startswith("/admin/")
        ):
            await self.app(scope, receive, send)
            return
        held: list[Message] = []

        async def hold(message: Message) -> None:
            held.append(message)

        try:
            await self.app(scope, receive, hold)
        except Exception:
            await self._finish(scope, 500, b"")
            raise
        start = next(m for m in held if m["type"] == "http.response.start")
        body = b"".join(m.get("body", b"") for m in held if m["type"] == "http.response.body")
        await self._finish(scope, start["status"], body)
        for message in held:
            await send(message)

    @staticmethod
    async def _finish(scope: Scope, status: int, body: bytes) -> None:
        pending = scope.get(SCOPE_KEY)
        if pending is None or pending.written:
            return
        entry = pending.entry
        entry.status = status
        entry.result = result_for(status)
        if entry.result != "ok":
            entry.details = {**entry.details, "error": _error(body, status)}
        pending.written = True
        await write_now(scope["app"].state.sessionmaker, entry)


def _error(body: bytes, status: int) -> str:
    try:
        detail = json.loads(body).get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):  # validation errors: only the messages, never the input
        return "; ".join(str(item.get("msg", "")) for item in detail if isinstance(item, dict))
    return f"HTTP {status}"
