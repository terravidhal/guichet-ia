"""Redis token-bucket rate limiter shared across all API instances."""

from __future__ import annotations

from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any, cast

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.metrics import RATE_LIMIT_DECISIONS_TOTAL

# Atomic token bucket. Capacity is the burst size, refill is per minute.
# Redis TIME avoids relying on clocks of individual API instances.
_TOKEN_BUCKET_SCRIPT = """
local key = KEYS[1]
local rate_per_minute = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local last = tonumber(data[2])
if tokens == nil or last == nil then
  tokens = capacity
  last = now
end
local elapsed = math.max(0, now - last)
local refill = rate_per_minute / 60
tokens = math.min(capacity, tokens + elapsed * refill)
local allowed = 0
local retry_after = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry_after = math.max(1, math.ceil((cost - tokens) / refill))
end
redis.call('HSET', key, 'tokens', tostring(tokens), 'ts', tostring(now))
redis.call('EXPIRE', key, 120)
return {allowed, tostring(tokens), retry_after}
"""


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class RateLimitExceededError(Exception):
    def __init__(self, result: RateLimitResult) -> None:
        super().__init__("Rate limit exceeded")
        self.result = result


class RateLimitBackendError(Exception):
    """Raised when Redis is unavailable; callers must fail closed."""


class RateLimiter:
    def __init__(self, redis: Redis, *, requests_per_minute: int, burst: int) -> None:
        self._redis = redis
        self._requests_per_minute = requests_per_minute
        self._burst = max(1, burst)
        self._script: str = _TOKEN_BUCKET_SCRIPT

    async def check(
        self, subject: str, *, scope: str = "api", cost: float = 1.0
    ) -> RateLimitResult:
        key = f"guichet:rate:{scope}:{subject}"
        try:
            raw = await cast(
                Awaitable[Any],
                self._redis.eval(
                    self._script,
                    1,
                    key,
                    str(self._requests_per_minute),
                    str(self._burst),
                    str(cost),
                ),
            )
        except RedisError as exc:
            RATE_LIMIT_DECISIONS_TOTAL.labels(outcome="backend_error").inc()
            raise RateLimitBackendError("Rate limit backend unavailable") from exc
        allowed = bool(int(raw[0]))
        remaining_raw = float(raw[1])
        retry_after = int(raw[2])
        result = RateLimitResult(
            allowed=allowed,
            limit=self._burst,
            remaining=max(0, int(remaining_raw)),
            retry_after=retry_after,
        )
        RATE_LIMIT_DECISIONS_TOTAL.labels(
            outcome="allowed" if allowed else "denied"
        ).inc()
        if not allowed:
            raise RateLimitExceededError(result)
        return result
