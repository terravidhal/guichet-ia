"""Schema, indexes, partitioning and migration roundtrip checks."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "agencies",
    "employees",
    "clients",
    "tickets",
    "payments",
    "documents",
    "chunks",
    "conversations",
    "conversation_messages",
    "approval_requests",
    "audit_events",
    "audit_chain_heads",
    "audit_chain_anchors",
    "agent_runs",
    "tool_calls",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
}


async def test_expected_tables_and_indexes_exist(db_session: AsyncSession) -> None:
    raw_tables: list[object] = list(
        (
            await db_session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            )
        )
        .scalars()
        .all()
    )
    tables = {str(name) for name in raw_tables}
    assert EXPECTED_TABLES.issubset(tables)

    raw_indexes: list[object] = list(
        (
            await db_session.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            )
        )
        .scalars()
        .all()
    )
    index_set = {str(name) for name in raw_indexes}
    for required in (
        "ix_chunks_embedding_hnsw",
        "ix_chunks_tsv_gin",
        "ux_documents_active_id",
        "ix_approval_requests_pending_expires",
        "ix_audit_events_created_brin",
        "ux_employees_email",
        "ux_tool_calls_idempotency_key",
        "ux_approval_requests_idempotency_key",
        "ix_tool_calls_run_created",
        "ix_agent_runs_created_at",
        "ix_agent_runs_employee_created",
        "ix_approval_requests_status_created",
        "ix_audit_events_chain_id",
        "ix_payments_ticket_created",
        "ix_payments_bet_reference",
        "ix_clients_email",
    ):
        assert required in index_set

    extension = await db_session.scalar(
        text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
    )
    assert extension == "vector"

    relkind = await db_session.scalar(
        text("SELECT relkind FROM pg_class WHERE relname = 'audit_events'")
    )
    relkind_value = relkind.decode() if isinstance(relkind, bytes) else relkind
    assert relkind_value == "p"

    revision = await db_session.scalar(text("SELECT version_num FROM alembic_version"))
    assert revision == "0009_fcfa_and_audit_anchors"

    raw_run_columns: list[object] = list(
        (
            await db_session.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'agent_runs'"
                )
            )
        )
        .scalars()
        .all()
    )
    run_columns = {str(name) for name in raw_run_columns}
    assert {"input_tokens", "output_tokens"}.issubset(run_columns)


def _run_alembic(database_url: str, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    env["APP_ENV"] = "test"
    env["ENV_FILE"] = "/dev/null"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(PROJECT_ROOT / "alembic.ini"), *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Alembic failed: {result.stderr.strip()}")


def test_migration_upgrade_downgrade_upgrade_roundtrip(
    base_settings: Settings,
) -> None:
    database_name = f"guichet_ia_mig_{uuid.uuid4().hex[:8]}"
    base_url = base_settings.async_database_url
    parts = urlsplit(base_url)
    test_url = urlunsplit(parts._replace(path=f"/{database_name}"))
    admin_dsn = urlunsplit(parts._replace(scheme="postgresql"))

    async def _admin(sql: str) -> None:
        connection = await asyncpg.connect(admin_dsn)
        try:
            await connection.execute(sql)
        finally:
            await connection.close()

    asyncio.run(_admin(f'CREATE DATABASE "{database_name}"'))
    try:
        _run_alembic(test_url, "upgrade", "head")

        async def _checks(after_downgrade: bool) -> str | None:
            dsn = urlunsplit(parts._replace(scheme="postgresql", path=f"/{database_name}"))
            connection = await asyncpg.connect(dsn)
            try:
                if after_downgrade:
                    value = await connection.fetchval(
                        "SELECT to_regclass('public.tickets')"
                    )
                    return str(value) if value is not None else None
                value = await connection.fetchval(
                    "SELECT version_num FROM alembic_version"
                )
                return str(value)
            finally:
                await connection.close()

        assert asyncio.run(_checks(after_downgrade=False)) == "0009_fcfa_and_audit_anchors"
        _run_alembic(test_url, "downgrade", "base")
        assert asyncio.run(_checks(after_downgrade=True)) is None
        _run_alembic(test_url, "upgrade", "head")
        assert asyncio.run(_checks(after_downgrade=False)) == "0009_fcfa_and_audit_anchors"
    finally:
        asyncio.run(_admin(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
