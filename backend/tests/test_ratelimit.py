"""Unit tests for the sliding-window limiter itself (no HTTP involved).

Covers L2: buckets must be evicted once aged out, otherwise `_hits` grows
by one entry per unique client key forever (slow memory-growth DoS).
"""
import time

import pytest
from fastapi import HTTPException

from backend.app.ratelimit import SlidingWindowRateLimiter


def test_expired_buckets_are_evicted():
    rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=0.1)
    rl.check("a")
    rl.check("b")
    assert set(rl._hits) == {"a", "b"}

    time.sleep(0.13)  # both buckets age out; sweep gate (window/4) elapses too
    rl.check("c")  # triggers the sweep
    assert "a" not in rl._hits and "b" not in rl._hits
    assert "c" in rl._hits


def test_window_frees_after_expiry():
    rl = SlidingWindowRateLimiter(max_requests=1, window_seconds=0.05)
    rl.check("x")
    with pytest.raises(HTTPException) as exc:
        rl.check("x")
    assert exc.value.status_code == 429

    time.sleep(0.06)
    rl.check("x")  # window slid — allowed again, no stale 429
