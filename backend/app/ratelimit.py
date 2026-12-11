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

import os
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
        self._last_sweep = 0.0

    def _sweep(self, now: float) -> None:
        """Evict buckets whose newest hit has aged out of the window.

        Without this, `_hits` grows by one entry per unique client key and is
        never shrunk (only the test-only `reset()` clears it) — a slow
        memory-growth DoS for anyone who can rotate source IPs (L2).
        """
        cutoff = now - self.window_seconds
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] < cutoff]:
            del self._hits[key]

    def check(self, key: str) -> None:
        """Record a hit for `key`, or raise HTTP 429 if the window is full."""
        now = time.monotonic()
        with self._lock:
            # Opportunistic sweep, at most once per quarter-window.
            if now - self._last_sweep >= self.window_seconds / 4:
                self._last_sweep = now
                self._sweep(now)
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


def client_key(request: Request) -> str:
    """Stable client identity for rate limiting.

    Behind a reverse proxy every connection comes from the proxy's own IP, so
    keying on the raw peer address would put ALL users in a single 10/min
    bucket (11 requests anywhere = global login lockout). When the app is
    explicitly told it runs behind a trusted proxy (TASKFLOW_TRUST_PROXY=1),
    use the first X-Forwarded-For entry instead. Off by default: the header
    is attacker-supplied on a direct connection and must not be trusted
    unless a proxy in front of us sets it.
    """
    if os.environ.get("TASKFLOW_TRUST_PROXY", "").strip().lower() in {"1", "true", "yes"}:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit_auth(request: Request) -> None:
    """FastAPI dependency guarding /api/auth/register and /api/auth/login."""
    auth_rate_limiter.check(client_key(request))
