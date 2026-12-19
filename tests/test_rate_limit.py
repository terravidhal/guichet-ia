"""Redis rate limiter: burst, denial and fail-closed behaviour."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.core.rate_limit import (
    RateLimitBackendError,
    RateLimiter,
    RateLimitExceededError,
)
from app.core.redis import close_redis, create_redis


class FailingRedis:
    async def eval(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RedisConnectionError("redis down")


async def test_token_bucket_allows_burst_then_denies(test_settings: Settings) -> None:
    redis_client = create_redis(test_settings)
    subject = f"test-{uuid.uuid4().hex}"
    key = f"guichet:rate:api:{subject}"
    try:
        await redis_client.delete(key)
        limiter = RateLimiter(redis_client, requests_per_minute=60, burst=2)
        first = await limiter.check(subject)
        assert first.allowed
        assert first.limit == 2
        assert first.remaining == 1
        second = await limiter.check(subject)
        assert second.allowed
        assert second.remaining == 0
        with pytest.raises(RateLimitExceededError) as exc_info:
            await limiter.check(subject)
        assert exc_info.value.result.retry_after >= 1
        assert exc_info.value.result.remaining == 0
    finally:
        await redis_client.delete(key)
        await close_redis(redis_client)


async def test_limiter_fails_closed_when_redis_is_unavailable() -> None:
    limiter = RateLimiter(
        FailingRedis(),  # type: ignore[arg-type]
        requests_per_minute=60,
        burst=2,
    )
    with pytest.raises(RateLimitBackendError):
        await limiter.check("any-subject")


async def test_limiter_uses_separate_buckets_per_subject(
    test_settings: Settings,
) -> None:
    redis_client: Redis = create_redis(test_settings)
    subject_a = f"test-{uuid.uuid4().hex}"
    subject_b = f"test-{uuid.uuid4().hex}"
    try:
        limiter = RateLimiter(redis_client, requests_per_minute=60, burst=1)
        await limiter.check(subject_a)
        await limiter.check(subject_b)
        with pytest.raises(RateLimitExceededError):
            await limiter.check(subject_a)
    finally:
        await redis_client.delete(
            f"guichet:rate:api:{subject_a}", f"guichet:rate:api:{subject_b}"
        )
        await close_redis(redis_client)
