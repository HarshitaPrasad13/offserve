"""Per-team token buckets kept in this process's memory (so run exactly one gateway worker)."""

import math
import time
from collections.abc import Callable


class TokenBucket:
    def __init__(self, capacity: int, refill_per_second: float, now: float) -> None:
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self.tokens = float(capacity)
        self.updated = now

    def take(self, now: float) -> float:
        """Take one token. Returns 0 if allowed, else the seconds to wait before retrying."""
        elapsed = max(0.0, now - self.updated)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_per_second)
        self.updated = now
        if self.tokens >= 1:
            self.tokens -= 1
            return 0.0
        return (1 - self.tokens) / self.refill_per_second


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: dict[str, TokenBucket] = {}

    def check(self, team: str, burst: int, refill_per_second: float) -> int:
        """Returns 0 if the request may go ahead, else Retry-After in whole seconds (>= 1)."""
        now = self._clock()
        bucket = self._buckets.get(team)
        if bucket is None:
            bucket = self._buckets[team] = TokenBucket(burst, refill_per_second, now)
        else:
            # Limits may have changed in the database since the last request.
            bucket.capacity = burst
            bucket.refill_per_second = refill_per_second
            bucket.tokens = min(bucket.tokens, burst)
        wait = bucket.take(now)
        return 0 if wait == 0 else max(1, math.ceil(wait))
