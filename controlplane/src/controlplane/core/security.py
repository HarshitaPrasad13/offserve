"""Checks on every /admin request: who is calling, and may they do this?"""

import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Header, HTTPException, Request, status
from sqlalchemy import text

from controlplane.core.audit import SCOPE_KEY, Entry, Pending, write_now
from controlplane.core.permissions import ADMIN_PREFIX, Role, allowed
from controlplane.features.audit.actions import describe


@dataclass(frozen=True)
class CurrentUser:
    """The logged-in person behind a request."""

    id: uuid.UUID
    session_id: uuid.UUID
    username: str
    role: str
    team: str | None

    def may_use_team(self, team: str) -> bool:
        """Deployers work with their own team's keys only."""
        return self.role != Role.DEPLOYER or self.team == team


def hash_token(token: str) -> str:
    """Tokens are long and random, so a fast hash is enough (passwords get argon2id)."""
    return hashlib.sha256(token.encode()).hexdigest()


def bearer_token(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_internal_token(setting: str) -> Callable[..., Awaitable[None]]:
    """A dependency that allows the request only with `Bearer <the token in settings.<setting>>`
    (Phase 5 step 3 rules 2, 5 and 7). Compared in constant time; the answer never names the
    token, and these reads are not audited."""

    async def check(request: Request, authorization: str | None = Header(default=None)) -> None:
        expected = getattr(request.app.state.settings, setting).get_secret_value()
        if not hmac.compare_digest(bearer_token(authorization).encode(), expected.encode()):
            raise _unauthorized("missing or wrong token")

    return check


_FIND_SESSION = text(
    "SELECT u.id, s.id AS session_id, u.username, u.role, t.name AS team "
    "FROM user_sessions s JOIN users u ON u.id = s.user_id LEFT JOIN teams t ON t.id = u.team_id "
    "WHERE s.token_hash = :hash AND s.expires_at > :now AND u.disabled_at IS NULL"
)


async def require_permission(
    request: Request, authorization: str | None = Header(default=None)
) -> CurrentUser:
    """Allow the request only for a logged-in user whose role may use this endpoint."""
    token = bearer_token(authorization)
    row = None
    if token:
        # Its own short session: the endpoint's work starts in a fresh transaction.
        async with request.app.state.sessionmaker() as session:
            found = await session.execute(
                _FIND_SESSION, {"hash": hash_token(token), "now": request.app.state.clock()}
            )
            row = found.one_or_none()
    if row is None:
        raise _unauthorized("not logged in or session expired; run platform login")
    user = CurrentUser(**row._mapping)
    # The route knows its path without the prefix it was included with.
    path = ADMIN_PREFIX + request.scope["route"].path
    if request.method == "GET" and allowed(user.role, request.method, path):
        return user  # reads are not recorded
    body = await request_body(request)
    action, target = describe(request.method, path, request.path_params, body, user.username)
    entry = Entry(
        username=user.username,
        role=user.role,
        action=action,
        target=target,
        at=request.app.state.clock(),
        details=body,
    )
    if not allowed(user.role, request.method, path):
        entry.result, entry.status = "denied", status.HTTP_403_FORBIDDEN
        entry.details = {}
        await write_now(request.app.state.sessionmaker, entry)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"your role ({user.role}) may not do this",
        )
    start_entry(request, entry)
    return user


def start_entry(request: Request, entry: Entry) -> None:
    """Keep the request's entry until it is written with the action, or after the answer."""
    route = request.scope.get("route")
    ok_status = getattr(route, "status_code", None) or status.HTTP_200_OK
    request.scope[SCOPE_KEY] = Pending(entry, ok_status)


async def request_body(request: Request) -> dict:
    """The request's JSON body as sent, or {} when it is not a JSON object."""
    try:
        body = json.loads(await request.body() or b"{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


async def require_setup_token(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    """ADMIN_TOKEN from .env. It only proves who may create the very first admin."""
    expected = request.app.state.settings.admin_token.get_secret_value()
    if not secrets.compare_digest(bearer_token(authorization).encode(), expected.encode()):
        raise _unauthorized("missing or wrong ADMIN_TOKEN")
    body = await request_body(request)
    entry = Entry(
        username="(admin token)",
        role="setup",
        action="init",
        target=str(body.get("username") or "-"),
        at=request.app.state.clock(),
    )
    start_entry(request, entry)


UNKNOWN_USER = "(unknown user)"


def start_login_entry(request: Request) -> None:
    """Who tried is filled in only if that user exists: an unknown name might be a password
    typed into the wrong field, so it is never stored."""
    entry = Entry(
        username=UNKNOWN_USER,
        role="-",
        action="login",
        target=UNKNOWN_USER,
        at=request.app.state.clock(),
    )
    start_entry(request, entry)
