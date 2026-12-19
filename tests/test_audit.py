"""Audit chain, redaction and append-only enforcement."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event, verify_audit_chain
from app.core.config import Settings
from app.db.models import AuditEvent, utcnow


async def test_audit_chain_is_valid_and_payload_is_redacted(
    db_session: AsyncSession,
) -> None:
    trace_id = uuid.uuid4().hex
    first = await record_audit_event(
        db_session,
        actor="employee-1",
        action="test.action",
        subject_type="ticket",
        subject_id="T-TEST-1",
        payload={
            "email": "camille.martin@example.test",
            "password": "Demo-Agent-2026!",
            "nested": {"iban": "FR7630006000011234567890189"},
        },
        trace_id=trace_id,
    )
    second = await record_audit_event(
        db_session,
        actor="employee-1",
        action="test.action",
        subject_type="ticket",
        subject_id="T-TEST-2",
        payload={"note": "ok"},
        trace_id=trace_id,
    )
    await db_session.commit()

    assert first.prev_hash != first.event_hash
    assert second.prev_hash == first.event_hash
    assert first.payload_redacted["password"] == "[REDACTED]"
    assert first.payload_redacted["email"] == "[REDACTED_EMAIL]"
    assert first.payload_redacted["nested"]["iban"] == "[REDACTED]"
    assert await verify_audit_chain(db_session)

    events = (
        await db_session.execute(
            select(AuditEvent)
            .where(AuditEvent.trace_id == trace_id)
            .order_by(AuditEvent.id)
        )
    ).scalars().all()
    assert [event.id for event in events] == [first.id, second.id]


async def test_audit_events_are_append_only(db_session: AsyncSession) -> None:
    event = await record_audit_event(
        db_session,
        actor="employee-2",
        action="test.append_only",
        subject_type="ticket",
        subject_id="T-TEST-3",
    )
    await db_session.commit()

    with pytest.raises(DBAPIError):
        await db_session.execute(
            update(AuditEvent)
            .where(AuditEvent.id == event.id, AuditEvent.created_at == event.created_at)
            .values(actor="tampered")
        )
        await db_session.flush()
    await db_session.rollback()
    assert await verify_audit_chain(db_session)


async def test_chain_verification_detects_broken_link(
    db_session: AsyncSession,
) -> None:
    bad = AuditEvent(
        trace_id=uuid.uuid4().hex,
        actor="attacker",
        action="test.broken",
        subject_type="ticket",
        subject_id="T-BAD",
        payload_redacted={},
        prev_hash="0" * 63 + "1",
        event_hash="f" * 64,
        created_at=utcnow(),
    )
    db_session.add(bad)
    await db_session.flush()
    assert not await verify_audit_chain(db_session)
    await db_session.rollback()


async def test_partitioned_audit_table_routes_to_a_partition(
    db_session: AsyncSession,
) -> None:
    await record_audit_event(
        db_session,
        actor="employee-3",
        action="test.partition",
        subject_type="ticket",
        subject_id="T-TEST-4",
    )
    await db_session.commit()
    stored = await db_session.execute(
        text(
            "SELECT tableoid::regclass::text FROM audit_events ORDER BY id DESC LIMIT 1"
        )
    )
    partition: object = stored.scalar_one()
    assert str(partition).startswith("audit_events")


def test_settings_default_retention_is_five_years() -> None:
    settings = Settings(_env_file=None)
    assert settings.audit_retention_days >= 1826
