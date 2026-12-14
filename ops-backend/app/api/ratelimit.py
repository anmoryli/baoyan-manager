"""Tiny in-process sliding-window rate limiter.

State lives in the worker process, so with several gunicorn workers the
effective limit is ``limit × workers``.  That is fine for the abuse this is
meant to stop (credential guessing); put a real limiter in Caddy if needed.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int = 60) -> None:
        self.limit = max(1, int(limit))
        self.window = max(1, int(window_seconds))
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    # -- every request counts -------------------------------------------------
    def allow(self, key: str) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``; counts the call when allowed."""
        now = time.monotonic()
        with self._lock:
            events = self._events.setdefault(key, deque())
            self._prune(events, now)
            if len(events) >= self.limit:
                return False, self._retry_after(events, now)
            events.append(now)
            return True, 0

    # -- only failures count --------------------------------------------------
    def blocked(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        with self._lock:
            events = self._events.get(key)
            if not events:
                return False, 0
            self._prune(events, now)
            if len(events) >= self.limit:
                return True, self._retry_after(events, now)
            return False, 0

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._events.setdefault(key, deque()).append(now)
            if len(self._events) > 4096:
                self._collect_garbage(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    # -- internals ------------------------------------------------------------
    def _prune(self, events: deque[float], now: float) -> None:
        cutoff = now - self.window
        while events and events[0] <= cutoff:
            events.popleft()

    def _retry_after(self, events: deque[float], now: float) -> int:
        return max(1, math.ceil(events[0] + self.window - now))

    def _collect_garbage(self, now: float) -> None:
        cutoff = now - self.window
        for key in [k for k, v in self._events.items() if not v or v[-1] <= cutoff]:
            del self._events[key]
