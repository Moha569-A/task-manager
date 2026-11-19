"""
A tiny in-memory sliding-window rate limiter for the auth endpoints.

Login and registration are the brute-force / credential-stuffing surface of
the app, so they are capped per client IP (default: 10 requests per 60 s).

This is intentionally dependency-free and process-local — perfect for the
single-process deployment this project targets. If you ever scale to
multiple workers, swap the storage for Redis (e.g. `slowapi` + Redis, or a
gateway-level rule) and keep the same 429 contract.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int, window_seconds: float):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        """Record a hit for `key`, or raise HTTP 429 if the window is full."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self.window_seconds:
                hits.popleft()
            if len(hits) >= self.max_requests:
                retry_after = int(self.window_seconds - (now - hits[0])) + 1
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many attempts. Please wait a moment and try again.",
                    headers={"Retry-After": str(retry_after)},
                )
            hits.append(now)

    def reset(self) -> None:
        """Clear all buckets (used by the test suite)."""
        with self._lock:
            self._hits.clear()


# 10 auth attempts per minute per IP — generous for humans, brutal for bots.
auth_rate_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)


def rate_limit_auth(request: Request) -> None:
    """FastAPI dependency guarding /api/auth/register and /api/auth/login."""
    key = request.client.host if request.client else "unknown"
    auth_rate_limiter.check(key)
