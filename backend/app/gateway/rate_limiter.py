"""Configurable rate limiting abstraction and in-memory sliding-window limiter.

Note: InMemoryRateLimiter keeps per-client windows in process memory and is
appropriate for single-process local development and testing. Distributed or
multi-worker production deployments must implement RateLimiter backed by Redis
or another shared atomic store.
"""

from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
import math
from threading import Lock
import time

from pydantic import BaseModel


class RateLimitDecision(BaseModel):
    """Outcome of checking and optionally consuming a client's rate quota."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int = 0
    bucket: str = "default"


class RateLimiter(ABC):
    """Abstract rate-limiter interface allowing drop-in Redis or distributed backends."""

    @abstractmethod
    def consume(self, client_key: str) -> RateLimitDecision:
        """Attempt to consume one request slot for client_key."""


class InMemoryRateLimiter(RateLimiter):
    """Thread-safe sliding-window in-memory rate limiter.

    Distributed production deployments should replace this with a Redis-backed
    RateLimiter implementation.
    """

    def __init__(
        self,
        *,
        max_requests: int = 20,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
        cleanup_interval: int = 250,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1.")
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1.")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._cleanup_interval = max(1, cleanup_interval)
        self._buckets: dict[str, deque[float]] = {}
        self._calls = 0
        self._lock = Lock()

    def consume(self, client_key: str) -> RateLimitDecision:
        """Record a request if under quota; otherwise compute Retry-After seconds."""
        key = client_key.strip() or "unknown"
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            self._calls += 1
            if self._calls % self._cleanup_interval == 0:
                self._prune_expired_buckets(cutoff)

            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                oldest = bucket[0]
                retry_after = max(1, math.ceil((oldest + self.window_seconds) - now))
                return RateLimitDecision(
                    allowed=False,
                    limit=self.max_requests,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            bucket.append(now)
            remaining = max(0, self.max_requests - len(bucket))
            return RateLimitDecision(
                allowed=True,
                limit=self.max_requests,
                remaining=remaining,
                retry_after_seconds=0,
            )

    def reset(self) -> None:
        """Clear all recorded buckets (useful in isolated tests)."""
        with self._lock:
            self._buckets.clear()
            self._calls = 0

    def _prune_expired_buckets(self, cutoff: float) -> None:
        stale_keys = [
            key
            for key, bucket in self._buckets.items()
            if not bucket or bucket[-1] <= cutoff
        ]
        for key in stale_keys:
            del self._buckets[key]


class TieredRateLimiter(RateLimiter):
    """Differentiated multi-bucket rate limiter isolating expensive endpoints cleanly."""

    def __init__(
        self,
        *,
        default_requests: int = 20,
        research_requests: int = 10,
        report_requests: int = 10,
        auth_requests: int = 15,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window_seconds = window_seconds
        self._limiters: dict[str, InMemoryRateLimiter] = {
            "default": InMemoryRateLimiter(
                max_requests=default_requests,
                window_seconds=window_seconds,
                clock=clock,
            ),
            "research_create": InMemoryRateLimiter(
                max_requests=research_requests,
                window_seconds=window_seconds,
                clock=clock,
            ),
            "report_generate": InMemoryRateLimiter(
                max_requests=report_requests,
                window_seconds=window_seconds,
                clock=clock,
            ),
            "auth": InMemoryRateLimiter(
                max_requests=auth_requests,
                window_seconds=window_seconds,
                clock=clock,
            ),
        }

    def consume(self, client_key: str, *, bucket: str = "default") -> RateLimitDecision:
        resolved_bucket = bucket if bucket in self._limiters else "default"
        decision = self._limiters[resolved_bucket].consume(client_key)
        return RateLimitDecision(
            allowed=decision.allowed,
            limit=decision.limit,
            remaining=decision.remaining,
            retry_after_seconds=decision.retry_after_seconds,
            bucket=resolved_bucket,
        )

    def reset(self) -> None:
        for limiter in self._limiters.values():
            limiter.reset()
