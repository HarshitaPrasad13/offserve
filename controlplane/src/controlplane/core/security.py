"""Checks on every /admin request: who is calling, and may they do this?"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass

from fastapi import Header, HTTPException, Request, status
from sqlalchemy import text

from controlplane.core.permissions import ADMIN_PREFIX, Role, allowed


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
    if not allowed(user.role, request.method, path):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"your role ({user.role}) may not do this",
        )
    return user


def require_setup_token(request: Request, authorization: str | None = Header(default=None)) -> None:
    """ADMIN_TOKEN from .env. It only proves who may create the very first admin."""
    expected = request.app.state.settings.admin_token.get_secret_value()
    if not secrets.compare_digest(bearer_token(authorization).encode(), expected.encode()):
        raise _unauthorized("missing or wrong ADMIN_TOKEN")
