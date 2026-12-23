"""Password rules, argon2id hashing, and the limit on failed logins."""

import asyncio
import math
from collections import defaultdict, deque
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from controlplane.features.users.errors import TooManyFailures

MIN_LENGTH = 15
MAX_LENGTH = 128
LENGTH_MESSAGE = f"password must have {MIN_LENGTH} to {MAX_LENGTH} characters"

_hasher = PasswordHasher()  # argon2id with the library's recommended settings (64 MiB per hash)
# Checked when the username is unknown, so that answer takes as long as a wrong password.
_NOBODY = _hasher.hash("no user has this password")


def check_length(password: str) -> str:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(LENGTH_MESSAGE)
    return password


class Passwords:
    """Hashes in a thread, two at a time: each hash needs 64 MiB and most of a CPU core."""

    def __init__(self) -> None:
        self._slots = asyncio.Semaphore(2)

    async def hash(self, password: str) -> str:
        async with self._slots:
            return await asyncio.to_thread(_hasher.hash, password)

    async def matches(self, password_hash: str | None, password: str) -> bool:
        async with self._slots:
            return await asyncio.to_thread(_matches, password_hash, password)


def _matches(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _NOBODY, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


class LoginLimiter:
    """At most 5 failed logins per username in 5 minutes. In memory: a restart resets it."""

    MAX_FAILURES = 5
    WINDOW = timedelta(minutes=5)

    def __init__(self) -> None:
        self._failures: defaultdict[str, deque[datetime]] = defaultdict(deque)

    def begin(self, username: str, now: datetime) -> None:
        """Count this try as failed until `succeeded` says otherwise, so that many tries sent
        at the same moment cannot all slip through. Raises TooManyFailures at the limit."""
        self._forget_old(now)
        failures = self._failures[username]
        if len(failures) >= self.MAX_FAILURES:
            wait = (failures[0] + self.WINDOW - now).total_seconds()
            raise TooManyFailures(max(1, math.ceil(wait)))
        failures.append(now)

    def succeeded(self, username: str) -> None:
        self._failures.pop(username, None)

    def _forget_old(self, now: datetime) -> None:
        for username, failures in list(self._failures.items()):
            while failures and failures[0] + self.WINDOW <= now:
                failures.popleft()
            if not failures:
                del self._failures[username]
