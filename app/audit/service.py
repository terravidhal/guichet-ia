"""Append-only, hash-chained audit trail."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_trace_id
from app.db.models import AuditEvent, utcnow
from app.guardrails.redaction import redact_mapping

GENESIS_HASH = "0" * 64
CHAIN_LOCK_KEY = 0x47554943


def _canonical_payload(payload: dict[str, Any]) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def compute_event_hash(
    *, prev_hash: str, payload: dict[str, Any], created_at_iso: str
) -> str:
    material = f"{prev_hash}|{_canonical_payload(payload)}|{created_at_iso}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


async def record_audit_event(
    session: AsyncSession,
    *,
    actor: str,
    action: str,
    subject_type: str,
    subject_id: str,
    payload: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> AuditEvent:
    """Append one redacted audit event while holding a transaction-scoped chain lock."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": CHAIN_LOCK_KEY}
    )
    previous = await session.execute(
        select(AuditEvent.event_hash)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(1)
    )
    prev_hash = previous.scalar_one_or_none() or GENESIS_HASH
    created_at = utcnow()
    redacted = redact_mapping(payload or {})
    if not isinstance(redacted, dict):
        redacted = {"value": redacted}
    event_hash = compute_event_hash(
        prev_hash=prev_hash,
        payload=redacted,
        created_at_iso=created_at.isoformat(),
    )
    event = AuditEvent(
        trace_id=trace_id or get_trace_id() or uuid.uuid4().hex,
        actor=actor,
        action=action,
        subject_type=subject_type,
        subject_id=subject_id,
        payload_redacted=redacted,
        prev_hash=prev_hash,
        event_hash=event_hash,
        created_at=created_at,
    )
    session.add(event)
    await session.flush()
    return event


async def list_audit_events(
    session: AsyncSession,
    *,
    trace_id: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    subject_type: str | None = None,
    subject_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[AuditEvent]:
    """Read audit events (newest first) with bounded pagination and filters."""
    bounded_limit = max(1, min(limit, 200))
    bounded_offset = max(0, offset)
    query = select(AuditEvent)
    if trace_id:
        query = query.where(AuditEvent.trace_id == trace_id)
    if actor:
        query = query.where(AuditEvent.actor == actor)
    if action:
        query = query.where(AuditEvent.action == action)
    if subject_type:
        query = query.where(AuditEvent.subject_type == subject_type)
    if subject_id:
        query = query.where(AuditEvent.subject_id == subject_id)
    if since is not None:
        query = query.where(AuditEvent.created_at >= since)
    if until is not None:
        query = query.where(AuditEvent.created_at <= until)
    result = await session.execute(
        query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(bounded_limit)
        .offset(bounded_offset)
    )
    return list(result.scalars())


async def verify_audit_chain(session: AsyncSession) -> bool:
    """Walk the whole chain and recompute every hash."""
    result = await session.execute(
        select(AuditEvent).order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
    )
    expected_prev = GENESIS_HASH
    for event in result.scalars():
        if event.prev_hash != expected_prev:
            return False
        recomputed = compute_event_hash(
            prev_hash=event.prev_hash,
            payload=event.payload_redacted,
            created_at_iso=event.created_at.astimezone(UTC).isoformat(),
        )
        if recomputed != event.event_hash:
            return False
        expected_prev = event.event_hash
    return True
