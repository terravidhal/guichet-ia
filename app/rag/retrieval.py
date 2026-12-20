"""Hybrid retrieval over active corpus chunks: pgvector + French full-text + RRF.

Ranking combines two ranked lists:
1. vector cosine similarity from pgvector (HNSW index);
2. French full-text ``ts_rank_cd`` over the generated ``tsv`` column (GIN index).
The lists are fused with Reciprocal Rank Fusion. A candidate is kept only when
it clears a semantic floor AND either enough meaningful query lexemes are
present in the chunk or the semantic match is very strong. That guardrail is
what produces a clean refusal for out-of-corpus questions.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, replace
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.rag.embeddings import Embedder

# Function words that add noise to lexical coverage. Domain words, negations
# and numbers are deliberately kept.
FRENCH_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "ai",
        "as",
        "au",
        "aux",
        "avec",
        "avez",
        "avons",
        "ce",
        "cet",
        "cette",
        "ces",
        "d",
        "de",
        "des",
        "du",
        "elle",
        "elles",
        "en",
        "es",
        "est",
        "et",
        "ete",
        "etaient",
        "etait",
        "etes",
        "etre",
        "eu",
        "eux",
        "il",
        "ils",
        "je",
        "l",
        "la",
        "le",
        "les",
        "leur",
        "leurs",
        "lui",
        "ma",
        "mais",
        "me",
        "mes",
        "moi",
        "mon",
        "ne",
        "nos",
        "notre",
        "nous",
        "on",
        "ont",
        "ou",
        "par",
        "pas",
        "pour",
        "pourquoi",
        "qu",
        "que",
        "quel",
        "quelle",
        "quelles",
        "quels",
        "qui",
        "quoi",
        "quand",
        "comment",
        "combien",
        "sa",
        "se",
        "ses",
        "si",
        "son",
        "sont",
        "suis",
        "sur",
        "ta",
        "te",
        "tes",
        "toi",
        "ton",
        "tu",
        "un",
        "une",
        "vos",
        "votre",
        "vous",
        "y",
        "paridemo",
    }
)
TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ÖØ-öø-ÿŒœ]+")

_VECTOR_SQL = text(
    """
    SELECT c.id,
           c.document_id,
           c.document_version,
           c.ordinal,
           c.section_path,
           c.content,
           d.title AS document_title,
           tsvector_to_array(c.tsv) AS lexemes,
           (1 - (c.embedding <=> CAST(:vec AS vector))) AS vector_score
    FROM chunks c
    JOIN documents d
      ON d.id = c.document_id AND d.version = c.document_version
    WHERE d.status = 'active'
    ORDER BY c.embedding <=> CAST(:vec AS vector), c.document_id, c.ordinal
    LIMIT :limit
    """
)

_LEXICAL_SQL = text(
    """
    SELECT c.id,
           c.document_id,
           c.document_version,
           c.ordinal,
           c.section_path,
           c.content,
           d.title AS document_title,
           tsvector_to_array(c.tsv) AS lexemes,
           (1 - (c.embedding <=> CAST(:vec AS vector))) AS vector_score,
           ts_rank_cd(c.tsv, to_tsquery('french', :tsq)) AS lexical_score
    FROM chunks c
    JOIN documents d
      ON d.id = c.document_id AND d.version = c.document_version
    WHERE d.status = 'active'
      AND c.tsv @@ to_tsquery('french', :tsq)
    ORDER BY lexical_score DESC, vector_score DESC, c.document_id, c.ordinal
    LIMIT :limit
    """
)

_LEXEMES_SQL = text(
    """
    SELECT lexeme
    FROM unnest(tsvector_to_array(to_tsvector('french', :text))) AS lexeme
    """
)


@dataclass(frozen=True, slots=True)
class RetrievedPassage:
    chunk_id: uuid.UUID
    document_id: str
    document_version: str
    document_title: str
    ordinal: int
    section_path: str
    content: str
    vector_score: float
    lexical_coverage: float
    rrf_score: float
    vector_rank: int
    lexical_rank: int | None

    @property
    def citation(self) -> str:
        return f"[{self.document_id} § {self.section_path}]"


@dataclass(slots=True)
class _Candidate:
    chunk_id: uuid.UUID
    document_id: str
    document_version: str
    document_title: str
    ordinal: int
    section_path: str
    content: str
    lexemes: frozenset[str]
    vector_score: float
    vector_rank: int
    lexical_rank: int | None = None
    lexical_coverage: float = 0.0
    rrf_score: float = 0.0


def filter_query_terms(question: str) -> str:
    """Keep meaningful tokens for lexical search and coverage computation."""
    tokens = [
        token.casefold()
        for token in TOKEN_RE.findall(question)
        if token.casefold() not in FRENCH_STOPWORDS
    ]
    return " ".join(tokens)


def _vector_literal(vector: list[float]) -> str:
    return json.dumps(vector, separators=(",", ":"))


def _tsquery_from_lexemes(lexemes: list[str]) -> str:
    return " | ".join("'" + lexeme.replace("'", "''") + "'" for lexeme in lexemes)


async def _query_lexemes(session: AsyncSession, question: str) -> list[str]:
    filtered = filter_query_terms(question)
    if not filtered:
        return []
    rows: list[Any] = list(
        (await session.execute(_LEXEMES_SQL, {"text": filtered})).scalars().all()
    )
    seen: set[str] = set()
    lexemes: list[str] = []
    for raw in rows:
        lexeme = str(raw)
        if lexeme and lexeme not in seen:
            seen.add(lexeme)
            lexemes.append(lexeme)
    return lexemes


def _candidate_from_row(
    row: Any, *, vector_rank: int, lexical_rank: int | None = None
) -> _Candidate:
    lexemes = cast(list[str], row.lexemes or [])
    return _Candidate(
        chunk_id=cast(uuid.UUID, row.id),
        document_id=str(row.document_id),
        document_version=str(row.document_version),
        document_title=str(row.document_title),
        ordinal=int(row.ordinal),
        section_path=str(row.section_path),
        content=str(row.content),
        lexemes=frozenset(str(lexeme) for lexeme in lexemes),
        vector_score=float(row.vector_score),
        vector_rank=vector_rank,
        lexical_rank=lexical_rank,
    )


def _lexical_coverage(query_lexemes: list[str], chunk_lexemes: frozenset[str]) -> float:
    if not query_lexemes:
        return 0.0
    matched = sum(1 for lexeme in query_lexemes if lexeme in chunk_lexemes)
    return matched / len(query_lexemes)


async def retrieve(
    session: AsyncSession,
    embedder: Embedder,
    settings: Settings,
    question: str,
    *,
    top_k: int | None = None,
) -> list[RetrievedPassage]:
    """Return grounded passages ranked by hybrid RRF, or an empty list."""
    limit_k = top_k if top_k is not None else settings.retrieval_top_k
    if limit_k <= 0:
        return []
    candidate_limit = max(settings.retrieval_candidate_limit, limit_k * 4)

    query_vector = await embedder.embed_query(question)
    vector_literal = _vector_literal(query_vector)
    query_lexemes = await _query_lexemes(session, question)

    vector_rows = (
        await session.execute(
            _VECTOR_SQL,
            {"vec": vector_literal, "limit": candidate_limit},
        )
    ).all()

    candidates: dict[uuid.UUID, _Candidate] = {}
    for index, row in enumerate(vector_rows, start=1):
        candidate = _candidate_from_row(row, vector_rank=index)
        candidates[candidate.chunk_id] = candidate

    if query_lexemes:
        lexical_rows = (
            await session.execute(
                _LEXICAL_SQL,
                {
                    "vec": vector_literal,
                    "tsq": _tsquery_from_lexemes(query_lexemes),
                    "limit": candidate_limit,
                },
            )
        ).all()
        for index, row in enumerate(lexical_rows, start=1):
            chunk_id = cast(uuid.UUID, row.id)
            existing = candidates.get(chunk_id)
            if existing is None:
                candidates[chunk_id] = _candidate_from_row(
                    row, vector_rank=candidate_limit + index, lexical_rank=index
                )
            else:
                existing.lexical_rank = index

    rrf_k = max(1, settings.retrieval_rrf_k)
    scored: list[_Candidate] = []
    for candidate in candidates.values():
        coverage = _lexical_coverage(query_lexemes, candidate.lexemes)
        rrf = 0.0
        if candidate.vector_rank <= candidate_limit:
            rrf += 1.0 / (rrf_k + candidate.vector_rank)
        if candidate.lexical_rank is not None:
            rrf += 1.0 / (rrf_k + candidate.lexical_rank)
        candidate = replace(candidate, lexical_coverage=coverage, rrf_score=rrf)
        if candidate.vector_score < settings.retrieval_min_score:
            continue
        strongly_semantic = candidate.vector_score >= settings.retrieval_strong_vector_score
        supported_vector_floor = max(
            settings.retrieval_min_score,
            settings.retrieval_supported_min_vector_score,
        )
        lexically_supported = (
            coverage >= settings.retrieval_min_lexical_coverage
            and candidate.vector_score >= supported_vector_floor
        )
        if strongly_semantic or lexically_supported:
            scored.append(candidate)

    scored.sort(
        key=lambda item: (
            -item.rrf_score,
            -item.vector_score,
            item.document_id,
            item.ordinal,
        )
    )
    selected: list[RetrievedPassage] = []
    seen_citations: set[str] = set()
    for candidate in scored:
        citation_key = f"{candidate.document_id}|{candidate.section_path}"
        if citation_key in seen_citations:
            continue
        seen_citations.add(citation_key)
        selected.append(
            RetrievedPassage(
                chunk_id=candidate.chunk_id,
                document_id=candidate.document_id,
                document_version=candidate.document_version,
                document_title=candidate.document_title,
                ordinal=candidate.ordinal,
                section_path=candidate.section_path,
                content=candidate.content,
                vector_score=candidate.vector_score,
                lexical_coverage=candidate.lexical_coverage,
                rrf_score=candidate.rrf_score,
                vector_rank=candidate.vector_rank,
                lexical_rank=candidate.lexical_rank,
            )
        )
        if len(selected) >= limit_k:
            break
    return selected
