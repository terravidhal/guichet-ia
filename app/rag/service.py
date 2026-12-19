"""RAG service: retrieval, grounded generation and Redis answer cache."""

from __future__ import annotations

import logging
import time

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.metrics import RAG_QUERIES_TOTAL, RAG_RETRIEVAL_DURATION_SECONDS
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
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._embedder = embedder
        self._cache = cache
        self._generator = generator or build_answer_generator(settings)

    async def ask(self, question: str) -> RagAnswer:
        normalized_question = " ".join(question.split())
        key = cache_key(normalized_question, self._settings)
        cached = await self._cache.get(key)
        if cached is not None:
            outcome = "refused" if cached.refused else "answered"
            RAG_QUERIES_TOTAL.labels(outcome=outcome, cache="hit").inc()
            return cached.model_copy(update={"cached": True})

        started = time.perf_counter()
        # The database connection is released before any LLM call.
        async with self._session_factory() as session:
            passages = await retrieve(
                session, self._embedder, self._settings, normalized_question
            )
        RAG_RETRIEVAL_DURATION_SECONDS.observe(time.perf_counter() - started)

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
            generated = await self._generator.generate(normalized_question, passages)
            result = RagAnswer(
                answer=generated.answer,
                citations=generated.citations,
                sources=[_source_view(passage) for passage in passages],
                refused=generated.refused,
                llm_mode=self._settings.llm_mode,
                cached=False,
            )

        await self._cache.set(key, result)
        outcome = "refused" if result.refused else "answered"
        RAG_QUERIES_TOTAL.labels(outcome=outcome, cache="miss").inc()
        logger.info(
            "rag_ask_completed",
            extra={
                "llm_mode": result.llm_mode,
                "refused": result.refused,
                "passages": len(passages),
                "citations": result.citations,
            },
        )
        return result
