"""RAG tests: chunking, ingestion, hybrid retrieval, grounded /ask and refusal."""

from __future__ import annotations

import asyncio
import itertools
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text

from app.core.config import Settings
from app.db.models import Chunk, Document
from app.db.session import create_db_engine, create_session_factory
from app.rag.cache import cache_key
from app.rag.chunking import chunk_markdown, split_long_text
from app.rag.generator import (
    GroundingViolationError,
    LiveAnswerGenerator,
)
from app.rag.ingest import ingest_corpus
from app.rag.jobs import ingest_corpus_job
from app.rag.retrieval import RetrievedPassage, retrieve

CORPUS_CASES: list[tuple[str, str, str]] = [
    (
        "Quelle est la retenue sur les gains d'un pari hippique ?",
        "03-paiement-gains-et-delais",
        "2. Retenue sur les gains",
    ),
    (
        "Quel est le délai de paiement d'un gain hippique en agence au-delà de 500 000 FCFA ?",
        "03-paiement-gains-et-delais",
        "3. Gains hippiques",
    ),
    (
        "Quelles sont les durées d'auto-exclusion proposées ?",
        "06-jeu-responsable-auto-exclusion",
        "2.1 Durées proposées",
    ),
    (
        "Quels sont les plafonds de retrait pour un niveau 2 ?",
        "03-paiement-gains-et-delais",
        "5.1 Retraits",
    ),
    (
        "Quel est le montant maximum de dépôt en espèces en agence par jour ?",
        "03-paiement-gains-et-delais",
        "5.2 Dépôts",
    ),
    (
        "Comment changer son IBAN ?",
        "05-verification-identite-kyc",
        "6. Règles relatives à l'IBAN",
    ),
    (
        "Quel est l'âge minimum pour parier ?",
        "09-faq-client",
        "1. Quel est l'âge minimum pour parier ?",
    ),
    (
        "Combien de temps un ticket gagnant reste-t-il valable ?",
        "03-paiement-gains-et-delais",
        "6. Tickets échus, doublons et incidents",
    ),
    (
        "Quelle est la durée de conservation des pièces d'identité KYC ?",
        "14-protection-donnees-conservation",
        "3. Durées de conservation",
    ),
    (
        "Quels sont les horaires des agences le samedi ?",
        "12-horaires-et-calendrier",
        "1. Horaires des agences",
    ),
    (
        "Quelles actions sont classées comme écriture sensible avec validation "
        "humaine obligatoire ?",
        "17-actions-sensibles-validation-humaine",
        "2.3 Écriture sensible (proposition + validation humaine obligatoire)",
    ),
    (
        "Un client peut-il annuler un pari dans les 5 minutes ?",
        "10-remboursements-et-annulations",
        "3. Procédure d'annulation volontaire (règle des 5 minutes)",
    ),
    (
        "Comment signaler un soupçon de fraude ?",
        "11-fraude-et-lutte-blanchiment",
        "6. Signalement de soupçon et confidentialité",
    ),
    (
        "Quel est le délai pour saisir le médiateur ?",
        "04-procedure-reclamation",
        "6. Médiation",
    ),
    (
        "Quels sont les délais pour déposer une réclamation ?",
        "04-procedure-reclamation",
        "2. Délais pour réclamer",
    ),
]

OUT_OF_CORPUS_CASES: list[str] = [
    "Quelle est la capitale de l'Australie ?",
    "Comment faire cuire des pâtes à la carbonara ?",
    "Quel est le prix du bitcoin aujourd'hui ?",
    "Quelle est la météo prévue demain à Port-Démo ?",
    "Quelle est la politique de congés payés de PariDemo ?",
    "Qui a gagné le tournoi de Wimbledon en 1999 ?",
]


@pytest.fixture(scope="session")
def ingested_corpus(test_settings: Settings) -> dict[str, int]:
    async def _run() -> dict[str, int]:
        engine = create_db_engine(test_settings)
        factory = create_session_factory(engine)
        try:
            return await ingest_corpus(test_settings, factory)
        finally:
            await engine.dispose()

    return asyncio.run(_run())


async def _login(client: httpx.AsyncClient, settings: Settings) -> dict[str, str]:
    response = await client.post(
        "/auth/token",
        data={
            "username": settings.seed_agent_email,
            "password": settings.seed_agent_password.get_secret_value(),
        },
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_chunking_keeps_headings_and_overlap() -> None:
    long_paragraph = " ".join(
        f"phrase numero {index} avec des mots utiles pour le decoupage" for index in range(20)
    )
    body = (
        "## 1. Premier chapitre\n\n"
        "Introduction courte du premier chapitre.\n\n"
        "### 1.1 Sous-section\n\n"
        f"{long_paragraph}\n\n"
        "## 2. Second chapitre\n\n"
        "Contenu du second chapitre.\n"
    )
    chunks = chunk_markdown(
        body, fallback_title="Document test", max_chars=180, overlap_chars=50
    )
    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    assert len(chunks) >= 4
    assert chunks[0].section_path == "1. Premier chapitre"
    subsection_chunks = [c for c in chunks if c.section_path == "1.1 Sous-section"]
    assert len(subsection_chunks) >= 2
    assert "## 1. Premier chapitre" in subsection_chunks[0].content
    assert "### 1.1 Sous-section" in subsection_chunks[0].content
    assert any(c.section_path == "2. Second chapitre" for c in chunks)

    pieces = split_long_text(long_paragraph, max_chars=180, overlap_chars=60)
    assert len(pieces) >= 2
    assert all(len(piece) <= 180 for piece in pieces)
    assert all(len(piece) < len(long_paragraph) for piece in pieces)
    assert any(
        any(
            next_piece[:size] == previous[-size:]
            for size in range(8, min(len(previous), len(next_piece), 80))
        )
        for previous, next_piece in itertools.pairwise(pieces)
    )


async def test_ingestion_is_idempotent_and_stores_embeddings(
    app: FastAPI,
    test_settings: Settings,
    ingested_corpus: dict[str, int],
) -> None:
    assert ingested_corpus["documents"] + ingested_corpus["skipped"] == 17
    factory = app.state.session_factory
    async with factory() as session:
        active_documents = await session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.status == "active")
        )
        assert active_documents == 17
        chunk_count = await session.scalar(select(func.count()).select_from(Chunk))
        assert int(chunk_count or 0) >= 100
        missing_sections = await session.scalar(
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.section_path == "")
        )
        assert missing_sections == 0
        row = (
            await session.execute(
                text(
                    "SELECT vector_dims(embedding), length(tsv::text), count(*) "
                    "FROM chunks GROUP BY vector_dims(embedding), length(tsv::text) "
                    "LIMIT 1"
                )
            )
        ).one()
        assert int(row[0]) == 384
        assert int(row[1]) > 0

    again = await ingest_corpus(test_settings, factory)
    assert again == {"documents": 0, "skipped": 17, "chunks": 0}


async def test_arq_ingest_job_is_idempotent(
    app: FastAPI,
    test_settings: Settings,
    ingested_corpus: dict[str, int],
) -> None:
    result = await ingest_corpus_job(
        {
            "settings": test_settings,
            "session_factory": app.state.session_factory,
            "embedder": app.state.embedder,
        },
        False,
    )
    assert result == {"documents": 0, "skipped": 17, "chunks": 0}


async def test_hybrid_retrieval_finds_expected_sections(
    app: FastAPI,
    test_settings: Settings,
    ingested_corpus: dict[str, int],
) -> None:
    async with app.state.session_factory() as session:
        for question, expected_doc, expected_section in CORPUS_CASES:
            passages = await retrieve(
                session, app.state.embedder, test_settings, question
            )
            assert passages, question
            top_three = passages[:3]
            assert any(
                passage.document_id == expected_doc
                and passage.section_path == expected_section
                for passage in top_three
            ), (
                question,
                expected_doc,
                expected_section,
                [(p.document_id, p.section_path) for p in top_three],
            )
            assert all(
                passage.vector_score >= test_settings.retrieval_min_score
                for passage in passages
            )
            assert all(passage.rrf_score > 0 for passage in passages)
            assert len({passage.citation for passage in passages}) == len(passages)


async def test_out_of_corpus_retrieval_returns_no_passage(
    app: FastAPI,
    test_settings: Settings,
    ingested_corpus: dict[str, int],
) -> None:
    async with app.state.session_factory() as session:
        for question in OUT_OF_CORPUS_CASES:
            passages = await retrieve(
                session, app.state.embedder, test_settings, question
            )
            assert passages == [], question


async def test_ask_endpoint_is_authenticated_grounded_and_cached(
    client: httpx.AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    ingested_corpus: dict[str, int],
) -> None:
    unauthorized = await client.post(
        "/ask", json={"question": "Quelle est la retenue sur les gains ?"}
    )
    assert unauthorized.status_code == 401

    headers = await _login(client, test_settings)
    question = "Quelle est la retenue sur les gains d'un pari hippique ?"
    await app.state.redis.delete(cache_key(question, test_settings))

    response = await client.post(
        "/ask", headers=headers, json={"question": question}
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["refused"] is False
    assert body["llm_mode"] == "demo"
    assert body["cached"] is False
    assert body["citations"]
    assert body["sources"]
    source_citations = {source["citation"] for source in body["sources"]}
    assert set(body["citations"]).issubset(source_citations)
    assert all(citation in body["answer"] for citation in body["citations"])
    assert any(
        "03-paiement-gains-et-delais" in citation
        for citation in body["citations"]
    )
    assert "10 %" in body["answer"]
    assert "500 000" in body["answer"]

    cached = await client.post(
        "/ask", headers=headers, json={"question": question}
    )
    assert cached.status_code == 200
    assert cached.json()["cached"] is True
    assert cached.json()["answer"] == body["answer"]

    invalid = await client.post(
        "/ask", headers=headers, json={"question": "a"}
    )
    assert invalid.status_code == 422


async def test_ask_endpoint_refuses_out_of_corpus_questions(
    client: httpx.AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    ingested_corpus: dict[str, int],
) -> None:
    headers = await _login(client, test_settings)
    question = "Quelle est la capitale de l'Australie ?"
    await app.state.redis.delete(cache_key(question, test_settings))
    response = await client.post(
        "/ask", headers=headers, json={"question": question}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is True
    assert body["citations"] == []
    assert body["sources"] == []
    assert body["cached"] is False
    assert "pas de passage pertinent" in body["answer"]

    cached = await client.post(
        "/ask", headers=headers, json={"question": question}
    )
    assert cached.json()["cached"] is True
    assert cached.json()["refused"] is True


def _sample_passage() -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id=uuid.uuid4(),
        document_id="03-paiement-gains-et-delais",
        document_version="3.2",
        document_title="Paiement des gains, retenue et délais",
        ordinal=0,
        section_path="2. Retenue sur les gains",
        content="## 2. Retenue sur les gains\n\nUne retenue de 10 % s'applique.",
        vector_score=0.6,
        lexical_coverage=1.0,
        rrf_score=0.03,
        vector_rank=1,
        lexical_rank=1,
    )


async def test_live_generator_checks_citations_without_network(
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live_settings = test_settings.model_copy(
        update={"llm_api_key": SecretStr("pytest-only-not-a-real-key")}
    )
    generator = LiveAnswerGenerator(live_settings)
    passage = _sample_passage()

    async def valid_call(
        question: str,
        passages: list[RetrievedPassage],
        actor_id: str | None = None,
    ) -> str:
        assert question
        assert passages == [passage]
        return f"La retenue est de 10 %. {passage.citation}"

    monkeypatch.setattr(generator, "_call_llm", valid_call)
    answer = await generator.generate("Quelle est la retenue ?", [passage])
    assert answer.refused is False
    assert answer.citations == [passage.citation]

    async def invented_citation_call(
        question: str,
        passages: list[RetrievedPassage],
        actor_id: str | None = None,
    ) -> str:
        assert question
        assert passages == [passage]
        return "Une réponse inventée [99-document-inexistant § 1. Fausse section]"

    monkeypatch.setattr(generator, "_call_llm", invented_citation_call)
    with pytest.raises(GroundingViolationError):
        await generator.generate("Quelle est la retenue ?", [passage])


async def test_new_document_version_archives_old_chunks(
    app: FastAPI,
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    document_id = "99-test-version"
    settings = test_settings.model_copy(update={"corpus_dir": str(corpus_dir)})

    def write_document(version: str, rate: str) -> None:
        (corpus_dir / "99-test-version.md").write_text(
            "---\n"
            f'doc_id: "{document_id}"\n'
            'title: "Reglement de test"\n'
            f'version: "{version}"\n'
            'effective_date: "2026-01-01"\n'
            'tags: ["test"]\n'
            "---\n\n"
            "# Reglement de test\n\n"
            "## 1. Taux de test\n\n"
            f"Le taux de test applicable est de {rate} pour ce reglement fictif.\n",
            encoding="utf-8",
        )

    factory = app.state.session_factory

    async def cleanup() -> None:
        async with factory() as session:
            await session.execute(delete(Chunk).where(Chunk.document_id == document_id))
            await session.execute(delete(Document).where(Document.id == document_id))
            await session.commit()

    await cleanup()
    try:
        write_document("1.0", "12 %")
        first = await ingest_corpus(settings, factory)
        assert first["documents"] + first["skipped"] == 1
        async with factory() as session:
            passages = await retrieve(
                session, app.state.embedder, settings, "Quel est le taux de test ?"
            )
            assert any(
                p.document_id == document_id and p.document_version == "1.0"
                for p in passages
            )

        write_document("2.0", "7 %")
        second = await ingest_corpus(settings, factory)
        assert second["documents"] + second["skipped"] == 1
        async with factory() as session:
            passages = await retrieve(
                session, app.state.embedder, settings, "Quel est le taux de test ?"
            )
            assert passages
            assert all(
                p.document_version == "2.0"
                for p in passages
                if p.document_id == document_id
            )
            old = await session.get(Document, (document_id, "1.0"))
            new = await session.get(Document, (document_id, "2.0"))
            assert old is not None and old.status == "archived"
            assert new is not None and new.status == "active"
            old_chunks = await session.scalar(
                select(func.count())
                .select_from(Chunk)
                .where(
                    Chunk.document_id == document_id,
                    Chunk.document_version == "1.0",
                )
            )
            assert int(old_chunks or 0) == 1
    finally:
        await cleanup()
