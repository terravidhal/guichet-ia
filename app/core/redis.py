"""Async Redis client factory."""

from __future__ import annotations

from typing import cast

from redis.asyncio import Redis

from app.core.config import Settings


def create_redis(settings: Settings) -> Redis:
    return cast(
        Redis,
        Redis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_timeout=settings.redis_socket_timeout_seconds,
            socket_connect_timeout=settings.redis_socket_timeout_seconds,
        ),
    )


async def close_redis(client: Redis) -> None:
    await client.aclose()
