"""In-memory sliding-window rate limiter (stdlib only) for public write endpoints.

Per-process only: if multiple API workers run behind a reverse proxy, enforce shared limits
at the proxy layer as well.
"""

import math
import threading
import time
from collections import deque
from dataclasses import dataclass

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class RateLimitResult:
    """Decision for one request."""

    allowed: bool
    retry_after_seconds: int


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window counter keyed by client identifier."""

    def __init__(self, *, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, *, now: float | None = None) -> RateLimitResult:
        """Record one request for `key` if allowed, otherwise report Retry-After."""
        if self.max_requests <= 0:
            return RateLimitResult(allowed=True, retry_after_seconds=0)
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, math.ceil(bucket[0] + self.window_seconds - current))
                return RateLimitResult(allowed=False, retry_after_seconds=retry_after)
            bucket.append(current)
            # Prune completely stale keys occasionally to keep memory bounded.
            if len(self._hits) > 4096:
                stale = [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._hits[k]
            return RateLimitResult(allowed=True, retry_after_seconds=0)

    def reset(self) -> None:
        """Clear all recorded hits (for tests)."""
        with self._lock:
            self._hits.clear()


_limiters_lock = threading.Lock()
_limiters: dict[str, SlidingWindowRateLimiter] = {}


def get_rate_limiter(
    name: str, *, max_requests: int, window_seconds: int
) -> SlidingWindowRateLimiter:
    """Return a named limiter, recreating it if its configured limits changed."""
    with _limiters_lock:
        limiter = _limiters.get(name)
        if (
            limiter is None
            or limiter.max_requests != max_requests
            or limiter.window_seconds != window_seconds
        ):
            limiter = SlidingWindowRateLimiter(
                max_requests=max_requests, window_seconds=window_seconds
            )
            _limiters[name] = limiter
        return limiter


def client_key(request: Request) -> str:
    """Return a safe client identifier for rate limiting."""
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce_rate_limit(
    name: str, request: Request, *, max_requests: int, window_seconds: int
) -> None:
    """Raise HTTP 429 with Retry-After when the client exceeds its limit."""
    limiter = get_rate_limiter(name, max_requests=max_requests, window_seconds=window_seconds)
    result = limiter.check(client_key(request))
    if not result.allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests; please try again later",
            headers={"Retry-After": str(result.retry_after_seconds)},
        )


def reset_rate_limiters() -> None:
    """Clear every named limiter (used between tests)."""
    with _limiters_lock:
        for limiter in _limiters.values():
            limiter.reset()
