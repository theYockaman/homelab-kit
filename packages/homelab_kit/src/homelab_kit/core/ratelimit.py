"""A small in-memory rate limit: at most ``limit`` hits per key in a sliding ``window`` of seconds.

    attempts = RateLimit(limit=10, window=900)
    wait = attempts.blocked("203.0.113.7")   # seconds until another hit is allowed, or 0
    attempts.hit("203.0.113.7")

It lives in one process, which is how the API runs (one uvicorn process). A restart forgets every count, so use it
to slow guessing down, never as the only thing between a caller and a secret.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimit:
    """Count hits per key in a sliding window; thread-safe."""

    def __init__(self, limit: int, window: float, clock: Callable[[], float] = time.monotonic):
        """Allow ``limit`` hits per key within ``window`` seconds; ``clock`` is replaceable for tests."""
        if limit < 1 or window <= 0:
            raise ValueError("limit must be at least 1 and window positive")
        self.limit = limit
        self.window = window
        self.clock = clock
        self.hits: dict[str, deque[float]] = {}
        self.lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        """The key's hits still inside the window (older ones are dropped). Call with the lock held."""
        hits = self.hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if not hits:
            del self.hits[key]
            return deque()
        return hits

    def blocked(self, key: str) -> int:
        """Seconds (rounded up, at least 1) until ``key`` may be hit again, or 0 when it may now."""
        with self.lock:
            now = self.clock()
            hits = self._recent(key, now)
            if len(hits) < self.limit:
                return 0
            return max(1, math.ceil(hits[0] + self.window - now))

    def hit(self, key: str) -> None:
        """Count one hit for ``key``."""
        with self.lock:
            now = self.clock()
            self._recent(key, now)
            self.hits.setdefault(key, deque()).append(now)

    def take(self, key: str) -> int:
        """Count a hit unless ``key`` is blocked; returns the wait in seconds (0 means the hit was counted)."""
        with self.lock:
            now = self.clock()
            hits = self._recent(key, now)
            if len(hits) >= self.limit:
                return max(1, math.ceil(hits[0] + self.window - now))
            self.hits.setdefault(key, deque()).append(now)
            return 0

    def reset(self) -> None:
        """Forget every count."""
        with self.lock:
            self.hits.clear()
