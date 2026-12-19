"""Register corpus documents (metadata and SHA-256) in the database.

Chunking and local multilingual embeddings are delivered in the RAG milestone;
this socle command already validates frontmatter and keeps an auditable version
pointer for each document.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, cast

import yaml
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import Document
from app.db.session import create_db_engine, create_session_factory

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def parse_corpus_file(path: Path) -> tuple[dict[str, Any], str]:
    raw_bytes = path.read_bytes()
    text = raw_bytes.decode("utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"Missing YAML frontmatter in {path.name}")
    end = text.find("\n---", 4)
    if end == -1:
        raise ValueError(f"Unterminated YAML frontmatter in {path.name}")
    frontmatter = yaml.safe_load(text[4:end]) or {}
    if not isinstance(frontmatter, dict):
        raise ValueError(f"Invalid frontmatter in {path.name}")
    return cast(dict[str, Any], frontmatter), hashlib.sha256(raw_bytes).hexdigest()


async def ingest_corpus(
    settings: Settings, session_factory: async_sessionmaker[AsyncSession]
) -> dict[str, int]:
    corpus_dir = Path(settings.corpus_dir)
    if not corpus_dir.is_absolute():
        corpus_dir = PROJECT_ROOT / corpus_dir
    files = sorted(corpus_dir.glob("*.md"))
    registered = 0
    skipped = 0
    async with session_factory() as session:
        for path in files:
            meta, digest = parse_corpus_file(path)
            doc_id = str(meta["doc_id"])
            version = str(meta["version"])
            existing = await session.get(Document, (doc_id, version))
            if existing is not None and existing.status == "active" and existing.sha256 == digest:
                skipped += 1
                continue
            await session.execute(
                update(Document)
                .where(Document.id == doc_id, Document.status == "active")
                .values(status="archived")
            )
            effective_date = meta.get("effective_date")
            parsed_date = (
                date.fromisoformat(str(effective_date)) if effective_date is not None else None
            )
            tags = meta.get("tags") or []
            if existing is None:
                existing = Document(
                    id=doc_id,
                    version=version,
                    title=str(meta["title"]),
                    path=str(path.relative_to(PROJECT_ROOT)),
                    sha256=digest,
                    status="active",
                    effective_date=parsed_date,
                    tags=list(tags) if isinstance(tags, list) else [],
                )
                session.add(existing)
            else:
                existing.title = str(meta["title"])
                existing.path = str(path.relative_to(PROJECT_ROOT))
                existing.sha256 = digest
                existing.status = "active"
                existing.effective_date = parsed_date
                existing.tags = list(tags) if isinstance(tags, list) else []
            registered += 1
        await session.commit()
    return {"documents": registered, "skipped": skipped}


async def _main() -> None:
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        counts = await ingest_corpus(settings, session_factory)
    finally:
        await engine.dispose()
    print(
        json.dumps(
            {
                "status": "ok",
                "documents_registered": counts["documents"],
                "documents_skipped": counts["skipped"],
                "chunks_indexed": 0,
                "note": "Chunking and embeddings are delivered with the RAG milestone.",
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(_main())
