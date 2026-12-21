"""Per-team token buckets and Retry-After."""

from gateway.features.ratelimit.service import RateLimiter, TokenBucket


def test_bucket_allows_burst_then_blocks():
    bucket = TokenBucket(capacity=3, refill_per_second=1.0, now=0.0)
    assert [bucket.take(0.0) for _ in range(3)] == [0.0, 0.0, 0.0]
    assert bucket.take(0.0) == 1.0


def test_bucket_refills_over_time_up_to_capacity():
    bucket = TokenBucket(capacity=2, refill_per_second=2.0, now=0.0)
    bucket.take(0.0)
    bucket.take(0.0)
    assert bucket.take(0.25) > 0  # only half a token back
    assert bucket.take(0.5) == 0.0
    assert bucket.take(100.0) == 0.0
    assert bucket.tokens == 1.0  # capped at capacity (2) before taking one


def test_rate_limiter_retry_after_is_whole_seconds_at_least_one():
    now = [0.0]
    limiter = RateLimiter(clock=lambda: now[0])
    assert limiter.check("t", burst=1, refill_per_second=0.4) == 0
    assert limiter.check("t", burst=1, refill_per_second=0.4) == 3  # 2.5 s rounded up
    now[0] = 2.4
    assert limiter.check("t", burst=1, refill_per_second=0.4) == 1  # 0.1 s rounds up to 1


def test_rate_limiter_buckets_are_per_team_and_follow_new_limits():
    limiter = RateLimiter(clock=lambda: 0.0)
    assert limiter.check("a", burst=1, refill_per_second=1.0) == 0
    assert limiter.check("a", burst=1, refill_per_second=1.0) > 0
    assert limiter.check("b", burst=1, refill_per_second=1.0) == 0

    assert limiter.check("c", burst=5, refill_per_second=1.0) == 0  # 4 tokens left
    assert limiter.check("c", burst=1, refill_per_second=1.0) == 0  # clamped to 1, then taken
    assert limiter.check("c", burst=1, refill_per_second=1.0) > 0
