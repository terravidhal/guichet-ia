"""Append-only, hash-chained audit trail sharded across independent chains.

A single global hash chain serializes every audit write on one PostgreSQL
row/advisory lock. Under concurrent load that lock queue dominates latency.
Events are therefore partitioned into ``AUDIT_CHAIN_COUNT`` independent
chains chosen by hashing the trace id (all events of one request stay in the
same chain, in order). Each chain keeps its head hash in
``audit_chain_heads`` and is locked with ``SELECT ... FOR UPDATE``; 64 chains
remove the global serialization while every event remains tamper-evident.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_trace_id
from app.db.models import AuditChainAnchor, AuditChainHead, AuditEvent, utcnow
from app.guardrails.redaction import redact_mapping

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64
AUDIT_CHAIN_COUNT = 4096
CHAIN_LOCK_KEY = 0x47554943


@dataclass(frozen=True, slots=True)
class AuditEntry:
    actor: str
    action: str
    subject_type: str
    subject_id: str
    payload: dict[str, Any] | None = None
    trace_id: str | None = None


_audit_collector: ContextVar[list[AuditEntry] | None] = ContextVar(
    "guichet_audit_collector", default=None
)


@contextmanager
def collect_audit_events() -> Iterator[list[AuditEntry]]:
    """Buffer audit entries for one request and flush them in one transaction."""
    entries: list[AuditEntry] = []
    token = _audit_collector.set(entries)
    try:
        yield entries
    finally:
        _audit_collector.reset(token)


async def emit_audit_events(
    session_factory: async_sessionmaker[AsyncSession],
    entries: Sequence[AuditEntry],
) -> list[AuditEvent]:
    """Queue audit entries when a request collector is active, else persist now."""
    if not entries:
        return []
    collector = _audit_collector.get()
    if collector is not None:
        collector.extend(entries)
        return []
    async with session_factory() as session:
        async with session.begin():
            return await record_audit_events(session, entries)


def chain_id_for_trace(trace_id: str) -> int:
    digest = hashlib.sha256(trace_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:2], "big") % AUDIT_CHAIN_COUNT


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


async def record_audit_events(
    session: AsyncSession,
    entries: Sequence[AuditEntry],
) -> list[AuditEvent]:
    """Append redacted events atomically; the database computes chain hashes.

    A single call to the ``audit_append`` PL/pgSQL function locks the shard,
    links and inserts all events (SHA-256 is computed in PostgreSQL) and
    updates the head in one round trip.
    """
    if not entries:
        return []
    resolved_traces = [
        entry.trace_id or get_trace_id() or uuid.uuid4().hex for entry in entries
    ]
    groups: dict[int, list[dict[str, Any]]] = {}
    planned: list[dict[str, Any]] = []
    for index, (entry, trace_id) in enumerate(
        zip(entries, resolved_traces, strict=True)
    ):
        chain_id = chain_id_for_trace(trace_id)
        created_at = utcnow()
        redacted = redact_mapping(entry.payload or {})
        if not isinstance(redacted, dict):
            redacted = {"value": redacted}
        item = {
            "index": index,
            "chain_id": chain_id,
            "trace_id": trace_id,
            "actor": entry.actor,
            "action": entry.action,
            "subject_type": entry.subject_type,
            "subject_id": entry.subject_id,
            "payload": redacted,
            "canonical_payload": _canonical_payload(redacted),
            "created_at": created_at,
            "created_at_iso": created_at.isoformat(),
        }
        groups.setdefault(chain_id, []).append(item)
        planned.append(item)
    built: dict[int, AuditEvent] = {}
    for chain_id in sorted(groups):
        group = groups[chain_id]
        payload = json.dumps(
            [
                {
                    "trace_id": item["trace_id"],
                    "actor": item["actor"],
                    "action": item["action"],
                    "subject_type": item["subject_type"],
                    "subject_id": item["subject_id"],
                    "payload": item["payload"],
                    "canonical_payload": item["canonical_payload"],
                    "created_at": item["created_at"].isoformat(),
                    "created_at_iso": item["created_at_iso"],
                }
                for item in group
            ],
            ensure_ascii=False,
            default=str,
        )
        rows = (
            await session.execute(
                text(
                    "SELECT event_index, event_id, prev_hash, event_hash "
                    "FROM audit_append(:chain_id, CAST(:events AS jsonb))"
                ),
                {"chain_id": chain_id, "events": payload},
            )
        ).all()
        for row in rows:
            item = group[int(cast(int, row.event_index)) - 1]
            built[int(cast(int, item["index"]))] = AuditEvent(
                id=int(cast(int, row.event_id)),
                trace_id=item["trace_id"],
                actor=item["actor"],
                action=item["action"],
                subject_type=item["subject_type"],
                subject_id=item["subject_id"],
                payload_redacted=item["payload"],
                chain_id=chain_id,
                prev_hash=str(row.prev_hash),
                event_hash=str(row.event_hash),
                created_at=item["created_at"],
            )
    return [built[item["index"]] for item in planned]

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
    """Append one redacted audit event to its trace shard."""
    events = await record_audit_events(
        session,
        [
            AuditEntry(
                actor=actor,
                action=action,
                subject_type=subject_type,
                subject_id=subject_id,
                payload=payload,
                trace_id=trace_id,
            )
        ],
    )
    return events[0]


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
    """Walk every shard chain in insertion order and recompute every hash."""
    events = (
        await session.execute(
            select(AuditEvent).order_by(AuditEvent.chain_id.asc(), AuditEvent.id.asc())
        )
    ).scalars()
    anchors = {
        anchor.chain_id: anchor.last_hash
        for anchor in (
            await session.execute(select(AuditChainAnchor))
        ).scalars()
    }
    expected: dict[int, str] = {}
    for event in events:
        if event.chain_id < 0 or event.chain_id >= AUDIT_CHAIN_COUNT:
            logger.warning("audit_chain_unknown_shard", extra={"chain_id": event.chain_id})
            return False
        expected_prev = expected.get(
            event.chain_id, anchors.get(event.chain_id, GENESIS_HASH)
        )
        if event.prev_hash != expected_prev:
            return False
        recomputed = compute_event_hash(
            prev_hash=event.prev_hash,
            payload=event.payload_redacted,
            created_at_iso=event.created_at.astimezone(UTC).isoformat(),
        )
        if recomputed != event.event_hash:
            return False
        expected[event.chain_id] = event.event_hash
    heads = (
        await session.execute(
            select(AuditChainHead).order_by(AuditChainHead.chain_id.asc())
        )
    ).scalars()
    for head in heads:
        fallback = anchors.get(head.chain_id, GENESIS_HASH)
        if expected.get(head.chain_id, fallback) != head.prev_hash:
            return False
    return True
