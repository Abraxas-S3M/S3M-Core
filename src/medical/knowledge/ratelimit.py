"""Per-source token-bucket rate limits for NLM/NIH knowledge APIs."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Dict, Optional


Clock = Callable[[], float]


@dataclass
class TokenBucket:
    """Simple token bucket; rate is sustained requests per second."""

    rate_per_second: float
    capacity: Optional[float] = None
    clock: Clock = float
    _tokens: float = 0.0
    _last: float = 0.0
    _lock: threading.Lock = threading.Lock()

    def __post_init__(self) -> None:
        if self.rate_per_second <= 0:
            raise ValueError("rate_per_second must be positive")
        cap = self.capacity if self.capacity is not None else self.rate_per_second
        self.capacity = cap
        now = self.clock()
        self._tokens = cap
        self._last = now

    def consume(self, tokens: float = 1.0) -> float:
        """Reserve tokens; returns seconds to wait before the call may proceed (0 if ready)."""
        if tokens <= 0:
            return 0.0
        with self._lock:
            now = self.clock()
            elapsed = max(0.0, now - self._last)
            self._tokens = min(self.capacity, self._tokens + elapsed * self.rate_per_second)
            self._last = now
            if self._tokens >= tokens:
                self._tokens -= tokens
                return 0.0
            deficit = tokens - self._tokens
            wait = deficit / self.rate_per_second
            self._tokens = 0.0
            return wait

    def wait_turn(self, tokens: float = 1.0) -> None:
        delay = self.consume(tokens)
        if delay > 0:
            # Tests inject a fake clock; production sleeps real time.
            import time

            time.sleep(delay)


class RateLimiterRegistry:
    """One bucket per knowledge source_id."""

    def __init__(self, *, clock: Optional[Clock] = None) -> None:
        self._clock = clock or float
        self._buckets: Dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def configure(self, source_id: str, rate_per_second: float) -> None:
        with self._lock:
            self._buckets[source_id] = TokenBucket(rate_per_second=rate_per_second, clock=self._clock)

    def wait(self, source_id: str) -> None:
        bucket = self._buckets.get(source_id)
        if bucket is None:
            return
        bucket.wait_turn()
