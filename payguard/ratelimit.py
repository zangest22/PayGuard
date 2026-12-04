"""Sliding-window rate limiter (in memory, single process).

Fine for a prototype and a single worker. With several workers or servers, enforce limits at a shared
layer instead (reverse proxy, API gateway, or Redis).
"""
import math
import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_sec: float = 60.0, clock=time.monotonic):
        self.limit = limit
        self.window = window_sec
        self._clock = clock
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, dq: deque, now: float) -> None:
        while dq and now - dq[0] >= self.window:
            dq.popleft()

    def hit(self, key: str) -> tuple[bool, int]:
        """Record a request. Returns (allowed, seconds_until_retry)."""
        now = self._clock()
        with self._lock:
            dq = self._hits[key]
            self._prune(dq, now)
            if len(dq) >= self.limit:
                return False, max(1, math.ceil(self.window - (now - dq[0])))
            dq.append(now)
            return True, 0

    def record(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            dq = self._hits[key]
            self._prune(dq, now)
            dq.append(now)

    def blocked(self, key: str) -> tuple[bool, int]:
        now = self._clock()
        with self._lock:
            dq = self._hits[key]
            self._prune(dq, now)
            if len(dq) >= self.limit:
                return True, max(1, math.ceil(self.window - (now - dq[0])))
            return False, 0
