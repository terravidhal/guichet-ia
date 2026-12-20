"""Scheduled audit retention: future monthly partitions and traced purge."""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.logging import set_trace_context
from app.db.models import AuditChainAnchor
from app.db.session import create_db_engine, create_session_factory

logger = logging.getLogger(__name__)

PARTITION_NAME_RE = re.compile(r"^audit_events_(\d{4})_(\d{2})$")
BOUND_RE = re.compile(r"FROM \('([^']+)'\) TO \('([^']+)'\)")


@dataclass(frozen=True, slots=True)
class PurgeResult:
    retention_days: int
    cutoff: datetime
    dry_run: bool
    expired_partitions: list[str] = field(default_factory=list)
    purged_partitions: list[str] = field(default_factory=list)
    purged_rows: int = 0
    anchors_updated: int = 0
    trace_event_id: int | None = None


@dataclass(frozen=True, slots=True)
class RetentionJobResult:
    created_partitions: list[str]
    dry_run: bool
    retention_days: int
    expired_partitions: list[str]
    purged_partitions: list[str]
    purged_rows: int
    anchors_updated: int
    trace_event_id: int | None


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1, tzinfo=UTC)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(year, month + 1, 1, tzinfo=UTC)
    return start, end


def _pg_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S+00")


def _parse_bound(value: str) -> datetime | None:
    cleaned = value.strip().replace("+00", "+00:00")
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


async def ensure_future_audit_partitions(
    session: AsyncSession,
    *,
    months_ahead: int = 2,
    now: datetime | None = None,
) -> list[str]:
    """Create the current and upcoming monthly partitions (idempotent)."""
    reference = now or datetime.now(UTC)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    created: list[str] = []
    for offset in range(months_ahead + 1):
        absolute_month = reference.month - 1 + offset
        year = reference.year + absolute_month // 12
        month = absolute_month % 12 + 1
        start, end = _month_bounds(year, month)
        name = f"audit_events_{year:04d}_{month:02d}"
        exists = await session.scalar(
            text("SELECT to_regclass(:name)"), {"name": f"public.{name}"}
        )
        if exists is not None:
            continue
        await session.execute(
            text(
                f'CREATE TABLE IF NOT EXISTS "{name}" PARTITION OF audit_events '
                f"FOR VALUES FROM ('{_pg_timestamp(start)}') "
                f"TO ('{_pg_timestamp(end)}')"
            )
        )
        created.append(name)
    return created


async def _list_parent_partitions(
    session: AsyncSession,
) -> list[tuple[str, datetime, datetime]]:
    rows = (
        await session.execute(
            text(
                "SELECT child.relname, pg_get_expr(child.relpartbound, child.oid) "
                "FROM pg_inherits inheritance "
                "JOIN pg_class parent ON parent.oid = inheritance.inhparent "
                "JOIN pg_class child ON child.oid = inheritance.inhrelid "
                "WHERE parent.relname = 'audit_events' AND child.relkind = 'r'"
            )
        )
    ).all()
    partitions: list[tuple[str, datetime, datetime]] = []
    for raw_name, raw_bound in rows:
        name = str(raw_name)
        if PARTITION_NAME_RE.match(name) is None or not isinstance(raw_bound, str):
            continue
        bound = BOUND_RE.search(raw_bound)
        if bound is None:
            continue
        start = _parse_bound(bound.group(1))
        end = _parse_bound(bound.group(2))
        if start is None or end is None:
            continue
        partitions.append((name, start, end))
    return sorted(partitions, key=lambda item: (item[2], item[0]))


async def _count_rows(session: AsyncSession, partition_name: str) -> int:
    if PARTITION_NAME_RE.match(partition_name) is None:
        raise ValueError(f"Unexpected partition name: {partition_name}")
    count = await session.scalar(
        text(f'SELECT count(*) FROM "{partition_name}"')  # noqa: S608
    )
    return int(count or 0)


async def purge_expired_audit_partitions(
    session: AsyncSession,
    *,
    retention_days: int,
    now: datetime | None = None,
    dry_run: bool = False,
) -> PurgeResult:
    """Drop monthly partitions fully older than retention, leaving an audit trace."""
    if retention_days < 1:
        raise ValueError("retention_days must be positive")
    reference = now or datetime.now(UTC)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    cutoff = reference - timedelta(days=retention_days)
    partitions = await _list_parent_partitions(session)
    expired = [
        (name, start, end)
        for name, start, end in partitions
        if end <= cutoff
    ]
    expired_names = [name for name, _, _ in expired]
    if not expired_names:
        return PurgeResult(
            retention_days=retention_days,
            cutoff=cutoff,
            dry_run=dry_run,
            expired_partitions=[],
            purged_partitions=[],
            purged_rows=0,
            anchors_updated=0,
            trace_event_id=None,
        )
    if dry_run:
        rows = 0
        for name in expired_names:
            rows += await _count_rows(session, name)
        return PurgeResult(
            retention_days=retention_days,
            cutoff=cutoff,
            dry_run=True,
            expired_partitions=expired_names,
            purged_partitions=[],
            purged_rows=rows,
            anchors_updated=0,
            trace_event_id=None,
        )

    counts: dict[str, int] = {}
    for name in expired_names:
        counts[name] = await _count_rows(session, name)

    union_sql = " UNION ALL ".join(
        f'SELECT chain_id, id, event_hash FROM "{name}"'  # noqa: S608
        for name in expired_names
    )
    anchor_rows = (
        await session.execute(
            text(f"{union_sql} ORDER BY chain_id ASC, id ASC")
        )
    ).all()
    latest_per_chain: dict[int, tuple[int, str]] = {}
    for raw_chain, raw_id, raw_hash in anchor_rows:
        chain_key = int(str(raw_chain))
        latest_per_chain[chain_key] = (int(str(raw_id)), str(raw_hash))
    for chain_id, (event_id, event_hash) in latest_per_chain.items():
        anchor = await session.get(AuditChainAnchor, chain_id)
        if anchor is None:
            session.add(
                AuditChainAnchor(
                    chain_id=chain_id,
                    last_event_id=event_id,
                    last_hash=event_hash,
                )
            )
        else:
            anchor.last_event_id = event_id
            anchor.last_hash = event_hash
    await session.flush()

    for name in expired_names:
        if PARTITION_NAME_RE.match(name) is None:
            raise ValueError(f"Unexpected partition name: {name}")
        await session.execute(text(f'DROP TABLE "{name}"'))

    total_rows = sum(counts.values())
    trace_id = uuid.uuid4().hex
    trace_event = await record_audit_event(
        session,
        actor="system",
        action="audit.retention_purged",
        subject_type="audit_partition",
        subject_id=cutoff.strftime("%Y-%m-%d"),
        payload={
            "retention_days": retention_days,
            "cutoff": cutoff.isoformat(),
            "partitions": counts,
            "rows": total_rows,
            "anchors_updated": len(latest_per_chain),
        },
        trace_id=trace_id,
    )
    return PurgeResult(
        retention_days=retention_days,
        cutoff=cutoff,
        dry_run=False,
        expired_partitions=expired_names,
        purged_partitions=expired_names,
        purged_rows=total_rows,
        anchors_updated=len(latest_per_chain),
        trace_event_id=trace_event.id,
    )


async def audit_retention_job(
    ctx: dict[str, Any], dry_run: bool = False
) -> dict[str, Any]:
    """arq cron job: create future audit partitions and purge expired ones."""
    raw_job_id = ctx.get("job_id")
    job_id = str(raw_job_id) if raw_job_id is not None else uuid.uuid4().hex
    trace_id = job_id if len(job_id) == 32 else uuid.uuid4().hex
    set_trace_context(trace_id=trace_id, request_id=job_id)
    settings = ctx.get("settings")
    if not isinstance(settings, Settings):
        raise RuntimeError("Worker context is missing Settings")
    session_factory = ctx.get("session_factory")
    owned_engine = None
    if session_factory is None:
        owned_engine = create_db_engine(settings)
        session_factory = create_session_factory(owned_engine)
    if not callable(session_factory):
        raise RuntimeError("Worker context has an invalid session factory")
    try:
        async with session_factory() as session:
            async with session.begin():
                created = await ensure_future_audit_partitions(
                    session, months_ahead=settings.audit_partition_months_ahead
                )
                purge = await purge_expired_audit_partitions(
                    session,
                    retention_days=settings.audit_retention_days,
                    dry_run=dry_run,
                )
        result = RetentionJobResult(
            created_partitions=created,
            dry_run=dry_run,
            retention_days=purge.retention_days,
            expired_partitions=purge.expired_partitions,
            purged_partitions=purge.purged_partitions,
            purged_rows=purge.purged_rows,
            anchors_updated=purge.anchors_updated,
            trace_event_id=purge.trace_event_id,
        )
        logger.info(
            "audit_retention_job_completed",
            extra={
                "created_partitions": created,
                "purged_partitions": purge.purged_partitions,
                "purged_rows": purge.purged_rows,
                "dry_run": dry_run,
            },
        )
        return {
            "status": "ok",
            "created_partitions": result.created_partitions,
            "dry_run": result.dry_run,
            "retention_days": result.retention_days,
            "expired_partitions": result.expired_partitions,
            "purged_partitions": result.purged_partitions,
            "purged_rows": result.purged_rows,
            "anchors_updated": result.anchors_updated,
            "trace_event_id": result.trace_event_id,
        }
    finally:
        if owned_engine is not None:
            await owned_engine.dispose()


async def run_audit_retention(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    dry_run: bool = False,
) -> RetentionJobResult:
    result = await audit_retention_job(
        {"settings": settings, "session_factory": session_factory}, dry_run
    )
    return RetentionJobResult(
        created_partitions=list(result["created_partitions"]),
        dry_run=bool(result["dry_run"]),
        retention_days=int(result["retention_days"]),
        expired_partitions=list(result["expired_partitions"]),
        purged_partitions=list(result["purged_partitions"]),
        purged_rows=int(result["purged_rows"]),
        anchors_updated=int(result["anchors_updated"]),
        trace_event_id=(
            int(result["trace_event_id"])
            if result["trace_event_id"] is not None
            else None
        ),
    )
