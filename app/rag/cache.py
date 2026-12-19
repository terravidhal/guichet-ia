"""Redis cache for frequent RAG answers (shared by all stateless API instances)."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Awaitable
from typing import Any, cast

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.rag.schemas import RagAnswer

logger = logging.getLogger(__name__)


def cache_key(question: str, settings: Settings) -> str:
    normalized = " ".join(question.casefold().split())
    material = "|".join(
        [
            normalized,
            settings.embedding_model,
            settings.llm_mode,
            settings.llm_model if settings.llm_mode == "live" else "demo",
            str(settings.retrieval_top_k),
            str(settings.retrieval_min_score),
            str(settings.retrieval_supported_min_vector_score),
            str(settings.retrieval_min_lexical_coverage),
            str(settings.retrieval_strong_vector_score),
            str(settings.retrieval_rrf_k),
        ]
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"guichet:rag:answer:{digest}"


class RagAnswerCache:
    """Best-effort cache: Redis failures are logged and treated as a miss.

    Reads are allowed to continue when the cache is unavailable because the
    database remains the source of truth and no write action is involved.
    """

    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._redis = redis
        self._ttl_seconds = settings.retrieval_cache_ttl_seconds

    async def get(self, key: str) -> RagAnswer | None:
        if self._ttl_seconds <= 0:
            return None
        try:
            raw: object = await cast(Awaitable[Any], self._redis.get(key))
        except RedisError:
            logger.warning("rag_cache_unavailable", extra={"operation": "get"})
            return None
        if not isinstance(raw, (str, bytes)):
            return None
        try:
            return RagAnswer.model_validate_json(raw)
        except ValidationError:
            logger.warning("rag_cache_invalid_entry")
            return None

    async def set(self, key: str, answer: RagAnswer) -> None:
        if self._ttl_seconds <= 0:
            return
        payload = answer.model_copy(update={"cached": False}).model_dump_json()
        try:
            await cast(
                Awaitable[Any],
                self._redis.set(key, payload, ex=self._ttl_seconds),
            )
        except RedisError:
            logger.warning("rag_cache_unavailable", extra={"operation": "set"})
