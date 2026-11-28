"""Rate limiting for auth and upload endpoints.

The in-memory limiter is correct for a single API process. With multiple
uvicorn workers each holds its own counters, so the effective limit is
(workers x limit) — acceptable for the MVP, and the reason this sits behind
an interface: a Redis or Postgres backed limiter drops in without touching
the endpoints.
"""

from __future__ import annotations

import abc
import threading
import time
from collections import defaultdict, deque

from app.core.config import RateLimitRule


class RateLimiter(abc.ABC):
    @abc.abstractmethod
    def check(self, key: str, rule: RateLimitRule) -> tuple[bool, int]:
        """Consume one unit. Returns (allowed, retry_after_seconds)."""


class InMemoryRateLimiter(RateLimiter):
    """Sliding window over per-key request timestamps."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, rule: RateLimitRule) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - rule.window_seconds
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= rule.limit:
                retry_after = max(1, int(hits[0] + rule.window_seconds - now) + 1)
                return False, retry_after
            hits.append(now)
            return True, 0

    def reset(self) -> None:
        """Test helper; also used when reconfiguring limits at runtime."""
        with self._lock:
            self._hits.clear()


_limiter = InMemoryRateLimiter()


def get_rate_limiter() -> RateLimiter:
    return _limiter
