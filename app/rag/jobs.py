"""arq jobs for long-running RAG indexing work (executed by a separate worker)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from arq.connections import RedisSettings, create_pool

from app.core.config import Settings
from app.core.logging import set_trace_context
from app.db.session import create_db_engine, create_session_factory
from app.rag.embeddings import Embedder, LocalEmbedder
from app.rag.ingest import ingest_corpus

logger = logging.getLogger(__name__)


async def ingest_corpus_job(
    ctx: dict[str, Any], force: bool = False
) -> dict[str, int]:
    """Idempotent corpus ingestion job; safe to retry after a worker crash."""
    raw_job_id = ctx.get("job_id")
    job_id = str(raw_job_id) if raw_job_id is not None else uuid.uuid4().hex
    trace_id = job_id if len(job_id) == 32 else uuid.uuid4().hex
    set_trace_context(trace_id=trace_id, request_id=job_id)
    settings = ctx.get("settings")
    if not isinstance(settings, Settings):
        raise RuntimeError("Worker context is missing Settings")
    session_factory = ctx.get("session_factory")
    embedder = ctx.get("embedder")
    owned_engine = None
    if session_factory is None:
        owned_engine = create_db_engine(settings)
        session_factory = create_session_factory(owned_engine)
    if embedder is None:
        embedder = LocalEmbedder(settings)
    if not callable(session_factory):
        raise RuntimeError("Worker context has an invalid session factory")
    embedder_backend: Embedder = embedder
    try:
        counts = await ingest_corpus(
            settings,
            session_factory,
            embedder=embedder_backend,
            force=force,
        )
        logger.info(
            "rag_ingest_job_completed",
            extra={
                "documents_indexed": counts["documents"],
                "documents_skipped": counts["skipped"],
                "chunks_indexed": counts["chunks"],
            },
        )
        return counts
    finally:
        if owned_engine is not None:
            await owned_engine.dispose()


async def enqueue_ingestion(
    settings: Settings, *, force: bool = False
) -> str | None:
    """Enqueue the ingestion job on the Redis arq queue."""
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        job = await pool.enqueue_job(
            "ingest_corpus_job",
            force,
            _queue_name=settings.arq_queue_name,
        )
        return job.job_id if job is not None else None
    finally:
        await pool.aclose()
