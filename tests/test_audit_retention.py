"""Scheduled audit retention: future partitions, traced purge and arq cron."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.retention import (
    audit_retention_job,
    ensure_future_audit_partitions,
    purge_expired_audit_partitions,
)
from app.audit.service import GENESIS_HASH, compute_event_hash, verify_audit_chain
from app.core.config import Settings
from app.db.models import AuditEvent
from app.worker import WorkerSettings


async def test_future_audit_partitions_are_created_idempotently(
    db_session: AsyncSession,
) -> None:
    await db_session.execute(text('DROP TABLE IF EXISTS "audit_events_2027_02"'))
    await db_session.commit()
    now = datetime(2026, 12, 20, tzinfo=UTC)
    try:
        first = await ensure_future_audit_partitions(
            db_session, months_ahead=2, now=now
        )
        assert first == ["audit_events_2027_02"]
        await db_session.commit()
        second = await ensure_future_audit_partitions(
            db_session, months_ahead=2, now=now
        )
        assert second == []
        exists = await db_session.scalar(
            text("SELECT to_regclass('public.audit_events_2027_02')")
        )
        assert exists is not None
    finally:
        await db_session.execute(text('DROP TABLE IF EXISTS "audit_events_2027_02"'))
        await db_session.commit()


async def test_purge_expired_partition_leaves_trace_and_keeps_chain(
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    await db_session.execute(text('DROP TABLE IF EXISTS "audit_events_2020_01"'))
    await db_session.execute(
        text(
            "CREATE TABLE audit_events_2020_01 PARTITION OF audit_events "
            "FOR VALUES FROM ('2020-01-01 00:00:00+00') "
            "TO ('2020-02-01 00:00:00+00')"
        )
    )
    chain_id = await db_session.scalar(
        text(
            "SELECT chain_id FROM audit_chain_heads "
            "WHERE last_event_id IS NULL ORDER BY chain_id LIMIT 1"
        )
    )
    assert chain_id is not None
    chain = int(chain_id)
    created_at = datetime(2020, 1, 15, 12, 0, tzinfo=UTC)
    created_iso = created_at.isoformat()
    event_hash = compute_event_hash(
        prev_hash=GENESIS_HASH, payload={}, created_at_iso=created_iso
    )
    trace_id = uuid.uuid4().hex
    inserted = await db_session.execute(
        text(
            "INSERT INTO audit_events ("
            "trace_id, actor, action, subject_type, subject_id, payload_redacted, "
            "chain_id, prev_hash, event_hash, created_at"
            ") VALUES (:trace_id, 'test', 'test.old', 'ticket', 'T-OLD', "
            "'{}'::jsonb, :chain_id, :prev_hash, :event_hash, :created_at) "
            "RETURNING id"
        ),
        {
            "trace_id": trace_id,
            "chain_id": chain,
            "prev_hash": GENESIS_HASH,
            "event_hash": event_hash,
            "created_at": created_at,
        },
    )
    old_id = int(inserted.scalar_one())
    await db_session.execute(
        text(
            "UPDATE audit_chain_heads SET prev_hash = :event_hash, "
            "last_event_id = :event_id WHERE chain_id = :chain_id"
        ),
        {"event_hash": event_hash, "event_id": old_id, "chain_id": chain},
    )
    await db_session.commit()
    assert await verify_audit_chain(db_session)

    now = datetime(2026, 12, 20, tzinfo=UTC)
    dry = await purge_expired_audit_partitions(
        db_session, retention_days=1826, now=now, dry_run=True
    )
    assert dry.dry_run is True
    assert "audit_events_2020_01" in dry.expired_partitions
    assert dry.purged_partitions == []
    assert dry.trace_event_id is None
    assert (
        await db_session.scalar(text("SELECT to_regclass('public.audit_events_2020_01')"))
        is not None
    )
    await db_session.commit()

    result = await purge_expired_audit_partitions(
        db_session, retention_days=1826, now=now
    )
    await db_session.commit()
    assert result.purged_partitions == ["audit_events_2020_01"]
    assert result.purged_rows == 1
    assert result.anchors_updated == 1
    assert result.trace_event_id is not None
    assert (
        await db_session.scalar(text("SELECT to_regclass('public.audit_events_2020_01')"))
        is None
    )
    trace_event = await db_session.scalar(
        select(AuditEvent).where(AuditEvent.id == result.trace_event_id)
    )
    assert trace_event is not None
    assert trace_event.action == "audit.retention_purged"
    assert "audit_events_2020_01" in str(trace_event.payload_redacted)
    assert await verify_audit_chain(db_session)


async def test_worker_registers_daily_audit_retention_cron() -> None:
    assert audit_retention_job in WorkerSettings.functions
    cron_functions = [
        getattr(job, "coroutine", None) for job in WorkerSettings.cron_jobs
    ]
    assert audit_retention_job in cron_functions
    job = next(
        item
        for item in WorkerSettings.cron_jobs
        if getattr(item, "coroutine", None) is audit_retention_job
    )
    assert job.hour == 2
    assert job.minute == 0


async def test_audit_retention_job_returns_report(
    app: FastAPI, test_settings: Settings
) -> None:
    settings = test_settings.model_copy(
        update={"audit_partition_months_ahead": 0}
    )
    result = await audit_retention_job(
        {"settings": settings, "session_factory": app.state.session_factory},
        dry_run=True,
    )
    assert result["status"] == "ok"
    assert result["dry_run"] is True
    assert result["retention_days"] >= 1826
    assert isinstance(result["created_partitions"], list)
    assert isinstance(result["purged_partitions"], list)
    assert isinstance(result["expired_partitions"], list)

