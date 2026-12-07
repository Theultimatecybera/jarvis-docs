"""Rate limiter with Redis primary store and resilient in-memory fallback."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from jarvis.errors import ErrorCode, JarvisError


@dataclass(frozen=True)
class RateLimitResult:
    limit: int
    remaining: int
    reset_seconds: int


class RateLimiter:
    """Fixed-window per-key rate limiter emitting standard RateLimit-* headers."""

    def __init__(
        self, *, limit: int = 120, window_seconds: int = 60, redis: Redis | None = None
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._redis = redis
        self._local_counts: dict[str, tuple[int, int]] = {}

    async def check(self, key: str) -> RateLimitResult:
        now = int(time.time())
        bucket = now // self.window_seconds
        reset_seconds = max(1, (bucket + 1) * self.window_seconds - now)
        count: int | None = None

        if self._redis is not None:
            redis_key = f"jarvis:rl:{key}:{bucket}"
            try:
                count = int(await self._redis.incr(redis_key))
                if count == 1:
                    await self._redis.expire(redis_key, self.window_seconds + 5)
            except RedisError:
                count = None

        if count is None:
            prev_bucket, prev_count = self._local_counts.get(key, (-1, 0))
            count = prev_count + 1 if prev_bucket == bucket else 1
            self._local_counts[key] = (bucket, count)

        remaining = max(0, self.limit - count)
        result = RateLimitResult(limit=self.limit, remaining=remaining, reset_seconds=reset_seconds)
        if count > self.limit:
            raise JarvisError(
                ErrorCode.RATE_LIMITED,
                "Too many requests. Please slow down and try again.",
                headers={
                    "Retry-After": str(math.ceil(reset_seconds)),
                    "RateLimit-Limit": str(result.limit),
                    "RateLimit-Remaining": "0",
                    "RateLimit-Reset": str(result.reset_seconds),
                },
            )
        return result
