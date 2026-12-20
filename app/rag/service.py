"""RAG service: retrieval, grounded generation and Redis answer cache."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.service import AuditEntry, emit_audit_events
from app.core.config import Settings
from app.core.logging import get_trace_id
from app.core.metrics import RAG_QUERIES_TOTAL, RAG_RETRIEVAL_DURATION_SECONDS
from app.guardrails.redaction import redact_text
from app.rag.cache import RagAnswerCache, cache_key
from app.rag.embeddings import Embedder
from app.rag.generator import (
    REFUSAL_MESSAGE,
    AnswerGenerator,
    build_answer_generator,
)
from app.rag.retrieval import RetrievedPassage, retrieve
from app.rag.schemas import RagAnswer, SourceView

logger = logging.getLogger(__name__)


def _excerpt(content: str) -> str:
    flat = " ".join(content.split())
    if len(flat) <= 320:
        return flat
    return flat[:317].rstrip() + "…"


def _source_view(passage: RetrievedPassage) -> SourceView:
    return SourceView(
        document_id=passage.document_id,
        document_title=passage.document_title,
        section=passage.section_path,
        citation=passage.citation,
        vector_score=round(passage.vector_score, 4),
        lexical_coverage=round(passage.lexical_coverage, 4),
        rrf_score=round(passage.rrf_score, 6),
        excerpt=_excerpt(passage.content),
    )


class RagService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        embedder: Embedder,
        cache: RagAnswerCache,
        generator: AnswerGenerator | None = None,
        redis: Any | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._embedder = embedder
        self._cache = cache
        self._generator = generator or build_answer_generator(settings, redis=redis)

    async def _record_search(
        self,
        *,
        actor: str,
        trace_id: str,
        question: str,
        result: RagAnswer | None,
        duration_ms: int,
        retrieval_duration_ms: int,
        error: str | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "query": question[:300],
            "duration_ms": duration_ms,
            "retrieval_duration_ms": retrieval_duration_ms,
            "llm_mode": self._settings.llm_mode,
            "error": error,
        }
        if result is not None:
            payload.update(
                {
                    "passages": len(result.sources),
                    "citations": result.citations,
                    "refused": result.refused,
                    "cached": result.cached,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                }
            )
        await emit_audit_events(
            self._session_factory,
            [
                AuditEntry(
                    actor=actor,
                    action="retrieval.search",
                    subject_type="rag_query",
                    subject_id=trace_id,
                    payload=payload,
                    trace_id=trace_id,
                )
            ],
        )

    async def ask(
        self,
        question: str,
        *,
        actor: str = "system",
        trace_id: str | None = None,
    ) -> RagAnswer:
        normalized_question = " ".join(redact_text(question).split())
        trace_ref = trace_id or get_trace_id() or uuid.uuid4().hex
        started = time.perf_counter()
        key = cache_key(normalized_question, self._settings)
        cached = await self._cache.get(key)
        if cached is not None:
            outcome = "refused" if cached.refused else "answered"
            RAG_QUERIES_TOTAL.labels(outcome=outcome, cache="hit").inc()
            result = cached.model_copy(update={"cached": True})
            await self._record_search(
                actor=actor,
                trace_id=trace_ref,
                question=normalized_question,
                result=result,
                duration_ms=int((time.perf_counter() - started) * 1000),
                retrieval_duration_ms=0,
            )
            return result

        retrieval_started = time.perf_counter()
        # The database connection is released before any LLM call.
        async with self._session_factory() as session:
            passages = await retrieve(
                session, self._embedder, self._settings, normalized_question
            )
        retrieval_seconds = time.perf_counter() - retrieval_started
        RAG_RETRIEVAL_DURATION_SECONDS.observe(retrieval_seconds)
        retrieval_ms = int(retrieval_seconds * 1000)

        try:
            if not passages:
                result = RagAnswer(
                    answer=REFUSAL_MESSAGE,
                    citations=[],
                    sources=[],
                    refused=True,
                    llm_mode=self._settings.llm_mode,
                    cached=False,
                )
            else:
                generated = await self._generator.generate(
                    normalized_question, passages, actor_id=actor
                )
                result = RagAnswer(
                    answer=generated.answer,
                    citations=generated.citations,
                    sources=[_source_view(passage) for passage in passages],
                    refused=generated.refused,
                    llm_mode=self._settings.llm_mode,
                    cached=False,
                    input_tokens=generated.input_tokens,
                    output_tokens=generated.output_tokens,
                )
        except Exception as exc:
            await self._record_search(
                actor=actor,
                trace_id=trace_ref,
                question=normalized_question,
                result=None,
                duration_ms=int((time.perf_counter() - started) * 1000),
                retrieval_duration_ms=retrieval_ms,
                error=type(exc).__name__,
            )
            raise

        await self._cache.set(key, result)
        duration_ms = int((time.perf_counter() - started) * 1000)
        outcome = "refused" if result.refused else "answered"
        RAG_QUERIES_TOTAL.labels(outcome=outcome, cache="miss").inc()
        await self._record_search(
            actor=actor,
            trace_id=trace_ref,
            question=normalized_question,
            result=result,
            duration_ms=duration_ms,
            retrieval_duration_ms=retrieval_ms,
        )
        logger.info(
            "rag_ask_completed",
            extra={
                "llm_mode": result.llm_mode,
                "refused": result.refused,
                "passages": len(passages),
                "citations": result.citations,
                "duration_ms": duration_ms,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            },
        )
        return result
