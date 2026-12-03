"""Unit tests for InMemoryRateLimiter."""

from app.gateway.rate_limiter import InMemoryRateLimiter


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_allows_requests_within_limit_and_blocks_excess() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_requests=3, window_seconds=60, clock=clock)

    d1 = limiter.consume("127.0.0.1")
    d2 = limiter.consume("127.0.0.1")
    d3 = limiter.consume("127.0.0.1")
    d4 = limiter.consume("127.0.0.1")

    assert d1.allowed is True and d1.remaining == 2
    assert d2.allowed is True and d2.remaining == 1
    assert d3.allowed is True and d3.remaining == 0
    assert d4.allowed is False and d4.remaining == 0
    assert d4.retry_after_seconds == 60


def test_sliding_window_resets_after_expiration() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_requests=2, window_seconds=30, clock=clock)

    assert limiter.consume("client-a").allowed is True
    clock.advance(10)
    assert limiter.consume("client-a").allowed is True
    assert limiter.consume("client-a").allowed is False

    # First slot expires after 30 seconds from initial call (now=131).
    clock.advance(21)
    decision = limiter.consume("client-a")
    assert decision.allowed is True
    assert decision.remaining == 0


def test_isolates_rate_limits_per_client_key() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_requests=1, window_seconds=60, clock=clock)

    assert limiter.consume("client-1").allowed is True
    assert limiter.consume("client-1").allowed is False
    assert limiter.consume("client-2").allowed is True
