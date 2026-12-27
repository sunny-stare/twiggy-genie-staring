"""Thread-safe in-memory rate-limiting helpers for the single-worker deployment.

Note: In-memory state resets on container restart and is scoped to one worker process.
Scaling to multiple workers or replicas requires replacing these with a shared store
such as Redis.
"""

from __future__ import annotations

import math
import time
from collections import deque
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from threading import Lock


def parse_retry_after_seconds(
    header: str | None,
    *,
    default: float = 60.0,
    max_seconds: float = 300.0,
) -> float:
    """Parse an HTTP Retry-After header (delta-seconds or HTTP-date), bounded safely."""
    wait = default
    if header:
        raw = header.strip()
        try:
            if raw.isascii() and raw.isdecimal():
                wait = float(int(raw))
            else:
                reset = parsedate_to_datetime(raw)
                wait = (reset - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            wait = default
    if wait < 0.0:
        return 0.0
    return min(wait, max_seconds)


class SlidingWindowRateLimiter:
    """Per-key sliding-window limiter with dynamic Retry-After and bounded memory."""

    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        if limit <= 0:
            raise ValueError("limit must be positive")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()
        self._ops = 0

    def _prune_key(self, key: str, cutoff: float) -> deque[float] | None:
        bucket = self._hits.get(key)
        if bucket is None:
            return None
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if not bucket:
            del self._hits[key]
            return None
        return bucket

    def _sweep_expired(self, cutoff: float) -> None:
        stale = [
            key
            for key, bucket in self._hits.items()
            if not bucket or bucket[-1] <= cutoff
        ]
        for key in stale:
            del self._hits[key]

    def check(self, key: str) -> tuple[bool, int]:
        """Record one hit for `key` if allowed; return `(allowed, retry_after_seconds)`."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            self._ops += 1
            if self._ops % 256 == 0:
                self._sweep_expired(cutoff)
            bucket = self._prune_key(key, cutoff)
            if bucket is not None and len(bucket) >= self.limit:
                retry_after = max(1, math.ceil((bucket[0] + self.window_seconds) - now))
                return False, retry_after
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._ops = 0
