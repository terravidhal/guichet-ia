"""Separate arq worker process for corpus ingestion and reindexing jobs."""

from __future__ import annotations

from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings

from app.audit.retention import audit_retention_job
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_db_engine, create_session_factory
from app.rag.embeddings import LocalEmbedder
from app.rag.jobs import ingest_corpus_job

_settings: Settings = get_settings()


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(_settings)
    ctx["settings"] = _settings
    ctx["engine"] = create_db_engine(_settings)
    ctx["session_factory"] = create_session_factory(ctx["engine"])
    ctx["embedder"] = LocalEmbedder(_settings)


async def shutdown(ctx: dict[str, Any]) -> None:
    embedder = ctx.get("embedder")
    if embedder is not None and hasattr(embedder, "close"):
        embedder.close()
    engine = ctx.get("engine")
    if engine is not None:
        await engine.dispose()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ingest_corpus_job, audit_retention_job]
    cron_jobs: ClassVar[list[Any]] = [
        cron(audit_retention_job, hour=2, minute=0, run_at_startup=False)
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(_settings.redis_url)
    queue_name = _settings.arq_queue_name
    max_jobs = _settings.arq_max_jobs
    job_timeout = _settings.arq_job_timeout_seconds
    max_tries = _settings.arq_max_tries
