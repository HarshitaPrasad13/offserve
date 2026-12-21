import secrets

from fastapi import Header, HTTPException, Request, status


def require_admin(request: Request, authorization: str | None = Header(default=None)) -> None:
    """Allow the request only with `Authorization: Bearer <CONTROLPLANE_ADMIN_TOKEN>`."""
    expected = request.app.state.settings.admin_token.get_secret_value()
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        token.strip().encode(), expected.encode()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid admin token",
            headers={"WWW-Authenticate": "Bearer"},
        )


# Who did an action, until Phase 5 adds named users. Stored as "added by" on models.
ADMIN_ACTOR = "admin"
