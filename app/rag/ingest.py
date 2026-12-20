"""Ingest the corpus: version documents, chunk by headings and index embeddings.

Long-running embedding work happens outside database transactions. Each document
is persisted in one short transaction that archives the previous active version,
writes the new chunks and activates the target version atomically. Re-running the
ingestion is idempotent: unchanged active documents with chunks are skipped.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.metrics import RAG_CHUNKS_INDEXED_TOTAL
from app.db.models import Chunk, Document
from app.db.session import create_db_engine, create_session_factory
from app.rag.chunking import (
    ChunkDraft,
    chunk_markdown,
    embeddable_text,
    load_corpus_file,
)
from app.rag.embeddings import Embedder, LocalEmbedder

PROJECT_ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)


async def _invalidate_answer_cache(settings: Settings) -> None:
    """Drop cached RAG answers after the indexed corpus changed."""
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        keys = [key async for key in redis.scan_iter(match="guichet:rag:answer:*")]
        for start in range(0, len(keys), 200):
            await redis.unlink(*keys[start : start + 200])
    except Exception as exc:
        logger.warning(
            "rag_cache_invalidation_failed", extra={"error_type": type(exc).__name__}
        )
    finally:
        await redis.aclose()


def parse_corpus_file(path: Path) -> tuple[dict[str, Any], str]:
    corpus_file = load_corpus_file(path)
    return corpus_file.metadata, corpus_file.sha256


async def _has_active_chunks(
    session_factory: async_sessionmaker[AsyncSession], doc_id: str, version: str
) -> bool:
    async with session_factory() as session:
        target = await session.get(Document, (doc_id, version))
        if (
            target is None
            or target.status != "active"
            or target.version != version
        ):
            return False
        count = await session.scalar(
            select(func.count())
            .select_from(Chunk)
            .where(
                Chunk.document_id == doc_id,
                Chunk.document_version == version,
            )
        )
        return bool(count and int(count) > 0)


async def _persist_document(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    doc_id: str,
    version: str,
    title: str,
    relative_path: str,
    digest: str,
    effective_date: date | None,
    tags: list[str],
    drafts: Sequence[ChunkDraft],
    vectors: Sequence[Sequence[float]],
    section_names: Sequence[str],
) -> None:
    async with session_factory() as session:
        async with session.begin():
            # Archive any other active version first: the partial unique index
            # allows only one active row per document id.
            await session.execute(
                update(Document)
                .where(
                    Document.id == doc_id,
                    Document.status == "active",
                    Document.version != version,
                )
                .values(status="archived")
            )
            target = await session.get(Document, (doc_id, version))
            if target is None:
                target = Document(
                    id=doc_id,
                    version=version,
                    title=title,
                    path=relative_path,
                    sha256=digest,
                    status="active",
                    effective_date=effective_date,
                    tags=tags,
                )
                session.add(target)
            else:
                target.title = title
                target.path = relative_path
                target.sha256 = digest
                target.status = "active"
                target.effective_date = effective_date
                target.tags = tags
            await session.flush()
            await session.execute(
                delete(Chunk).where(
                    Chunk.document_id == doc_id,
                    Chunk.document_version == version,
                )
            )
            session.add_all(
                Chunk(
                    document_id=doc_id,
                    document_version=version,
                    ordinal=draft.ordinal,
                    section_path=section_name,
                    content=draft.content,
                    embedding=[float(value) for value in vector],
                )
                for draft, vector, section_name in zip(
                    drafts, vectors, section_names, strict=True
                )
            )


async def ingest_corpus(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    embedder: Embedder | None = None,
    force: bool = False,
) -> dict[str, int]:
    corpus_dir = Path(settings.corpus_dir)
    if not corpus_dir.is_absolute():
        corpus_dir = PROJECT_ROOT / corpus_dir
    files = sorted(corpus_dir.glob("*.md"))
    embedding_backend: Embedder = embedder or LocalEmbedder(settings)

    registered = 0
    skipped = 0
    chunks_indexed = 0

    for path in files:
        corpus_file = load_corpus_file(path)
        meta = corpus_file.metadata
        digest = corpus_file.sha256
        doc_id = str(meta["doc_id"])
        version = str(meta["version"])
        title = str(meta["title"])

        if not force and await _has_active_chunks(session_factory, doc_id, version):
            async with session_factory() as session:
                target = await session.get(Document, (doc_id, version))
                if target is not None and target.sha256 == digest:
                    skipped += 1
                    continue

        drafts = chunk_markdown(
            corpus_file.body,
            fallback_title=title,
            max_chars=settings.chunk_max_chars,
            overlap_chars=settings.chunk_overlap_chars,
        )
        vectors = await embedding_backend.embed_documents(
            [
                embeddable_text(title, draft.section_path, draft.content)
                for draft in drafts
            ]
        )
        if len(vectors) != len(drafts):
            raise RuntimeError("Embedding backend returned a mismatched vector count")

        effective_date = meta.get("effective_date")
        parsed_date = (
            date.fromisoformat(str(effective_date)) if effective_date is not None else None
        )
        raw_tags = meta.get("tags") or []
        tags = [str(tag) for tag in raw_tags] if isinstance(raw_tags, list) else []
        try:
            relative_path = path.relative_to(PROJECT_ROOT).as_posix()
        except ValueError:
            relative_path = str(path)

        await _persist_document(
            session_factory,
            doc_id=doc_id,
            version=version,
            title=title,
            relative_path=relative_path,
            digest=digest,
            effective_date=parsed_date,
            tags=tags,
            drafts=drafts,
            vectors=vectors,
            section_names=[draft.section_path for draft in drafts],
        )
        registered += 1
        chunks_indexed += len(drafts)
        RAG_CHUNKS_INDEXED_TOTAL.inc(len(drafts))

    if registered > 0:
        await _invalidate_answer_cache(settings)

    return {
        "documents": registered,
        "skipped": skipped,
        "chunks": chunks_indexed,
    }


async def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Ingest and index the corpus")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-embed and replace active chunks even when documents are unchanged",
    )
    parser.add_argument(
        "--enqueue",
        action="store_true",
        help="Enqueue the ingestion job for the separate arq worker instead of running inline",
    )
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings)
    if args.enqueue:
        from app.rag.jobs import enqueue_ingestion

        job_id = await enqueue_ingestion(settings, force=bool(args.force))
        print(json.dumps({"status": "queued", "job_id": job_id}, ensure_ascii=False))
        return
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        counts = await ingest_corpus(settings, session_factory, force=bool(args.force))
    finally:
        await engine.dispose()
    print(
        json.dumps(
            {
                "status": "ok",
                "documents_indexed": counts["documents"],
                "documents_skipped": counts["skipped"],
                "chunks_indexed": counts["chunks"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(_main())
