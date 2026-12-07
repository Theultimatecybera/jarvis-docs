"""Unit tests for rate limiting and RateLimit-* headers."""

from __future__ import annotations

import pytest

from jarvis.errors import ErrorCode, JarvisError
from jarvis.monitoring.rate_limit import RateLimiter


async def test_rate_limiter_allows_then_blocks() -> None:
    limiter = RateLimiter(limit=2, window_seconds=60)
    r1 = await limiter.check("user:1")
    assert r1.limit == 2
    assert r1.remaining == 1

    r2 = await limiter.check("user:1")
    assert r2.remaining == 0

    with pytest.raises(JarvisError) as exc_info:
        await limiter.check("user:1")
    assert exc_info.value.code == ErrorCode.RATE_LIMITED
    assert exc_info.value.http_status == 429
    assert exc_info.value.headers["RateLimit-Remaining"] == "0"
