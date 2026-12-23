"""Checking the internal tokens (Phase 5 step 3): ROUTES_TOKEN and METRICS_TOKEN."""

import hmac


def bearer_matches(authorization: str | None, expected: str) -> bool:
    """True if the header is `Bearer <expected>`. Compared in constant time, so the answer's
    timing does not tell how much of a guess was right."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(token.strip().encode(), expected.encode())
