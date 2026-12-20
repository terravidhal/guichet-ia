"""Idempotent seed and corpus metadata ingestion."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import verify_password
from app.db.models import (
    Agency,
    Chunk,
    Client,
    Document,
    Employee,
    Payment,
    Ticket,
)
from app.db.seed import seed_database
from app.db.session import create_db_engine, create_session_factory
from app.rag.ingest import ingest_corpus


async def _counts(session: AsyncSession) -> dict[str, int]:
    models = {
        "agencies": Agency,
        "employees": Employee,
        "clients": Client,
        "tickets": Ticket,
        "payments": Payment,
    }
    result: dict[str, int] = {}
    for name, model in models.items():
        count = await session.scalar(select(func.count()).select_from(model))
        result[name] = int(count or 0)
    return result


async def test_seed_is_idempotent_and_passwords_are_hashed(
    test_settings: Settings,
) -> None:
    engine = create_db_engine(test_settings)
    factory = create_session_factory(engine)
    try:
        first = await seed_database(test_settings, factory)
        second = await seed_database(test_settings, factory)
        assert first == {
            "agencies": 8,
            "employees": 3,
            "clients": 10,
            "tickets": 10,
            "payments": 19,
        }
        assert second == first
        async with factory() as session:
            assert await _counts(session) == first
            employee = await session.scalar(
                select(Employee).where(
                    Employee.email == test_settings.seed_agent_email
                )
            )
            assert employee is not None
            assert employee.password_hash.startswith("$argon2")
            assert verify_password(
                test_settings.seed_agent_password.get_secret_value(),
                employee.password_hash,
            )
            assert (
                test_settings.seed_agent_password.get_secret_value()
                not in employee.password_hash
            )
            ticket = await session.get(Ticket, "T-2026-0041")
            assert ticket is not None
            assert ticket.priority == "P3"
            payment = await session.get(Payment, "P-2026-000101")
            assert payment is not None
            assert payment.amount_cents == 73_500_000
            assert payment.withholding_cents == 2_500_000
    finally:
        await engine.dispose()


async def test_corpus_registration_is_idempotent(
    test_settings: Settings,
) -> None:
    engine = create_db_engine(test_settings)
    factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    try:
        await ingest_corpus(test_settings, factory)
        first = await ingest_corpus(test_settings, factory)
        second = await ingest_corpus(test_settings, factory)
        assert first["documents"] + first["skipped"] == 17
        assert second["documents"] == 0
        assert second["skipped"] == 17
        async with factory() as session:
            active = await session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.status == "active")
            )
            assert active == 17
            chunk_count = await session.scalar(
                select(func.count()).select_from(Chunk)
            )
            assert int(chunk_count or 0) >= 17
            document = await session.get(Document, ("01-reglement-paris-hippiques", "3.2"))
            assert document is not None
            assert document.status == "active"
            assert len(document.sha256) == 64
    finally:
        await engine.dispose()
