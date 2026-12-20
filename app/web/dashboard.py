"""Aggregated dashboard queries for the internal Guichet IA console."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AgentRun, ApprovalRequest, AuditEvent, utcnow
from app.web.labels import category_label, status_label

AUTONOMOUS_STATUSES: tuple[str, ...] = ("completed", "clarification", "refused")


@dataclass(frozen=True, slots=True)
class CategoryMetric:
    category: str
    label: str
    count: int
    share: float


@dataclass(frozen=True, slots=True)
class StatusMetric:
    status: str
    label: str
    count: int
    share: float


@dataclass(frozen=True, slots=True)
class RecentRun:
    id: str
    created_at: datetime
    category: str | None
    category_label: str
    agent: str | None
    status: str
    status_label: str
    latency_ms: int | None
    request_excerpt: str
    trace_id: str


@dataclass(frozen=True, slots=True)
class DashboardMetrics:
    days: int
    since: datetime
    total_runs: int
    autonomous_runs: int
    autonomous_share: float
    pending_approvals: int
    oldest_pending_at: datetime | None
    guardrail_refusals: int
    avg_latency_ms: float | None
    categories: list[CategoryMetric]
    statuses: list[StatusMetric]
    recent_runs: list[RecentRun]


async def load_dashboard_metrics(
    session: AsyncSession,
    *,
    days: int,
    now: datetime | None = None,
) -> DashboardMetrics:
    reference = now or utcnow()
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    since = reference - timedelta(days=days)

    total_runs = int(
        await session.scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.created_at >= since)
        )
        or 0
    )

    approval_exists = (
        select(ApprovalRequest.id)
        .where(ApprovalRequest.run_id == AgentRun.id)
        .exists()
    )
    autonomous_runs = int(
        await session.scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(
                AgentRun.created_at >= since,
                AgentRun.status.in_(AUTONOMOUS_STATUSES),
                ~approval_exists,
            )
        )
        or 0
    )
    autonomous_share = autonomous_runs / total_runs if total_runs else 0.0

    pending_row = (
        await session.execute(
            select(
                func.count(ApprovalRequest.id),
                func.min(ApprovalRequest.created_at),
            ).where(ApprovalRequest.status == "pending")
        )
    ).one()
    pending_approvals = int(pending_row[0] or 0)
    oldest_pending_at = pending_row[1]

    guardrail_refusals = int(
        await session.scalar(
            select(func.count(func.distinct(AuditEvent.trace_id))).where(
                AuditEvent.created_at >= since,
                or_(
                    AuditEvent.action == "guardrail.off_topic",
                    and_(
                        AuditEvent.action == "guardrail.output",
                        AuditEvent.payload_redacted["blocked"].astext == "true",
                    ),
                ),
            )
        )
        or 0
    )

    avg_latency_raw = await session.scalar(
        select(func.avg(AgentRun.latency_ms)).where(
            AgentRun.created_at >= since,
            AgentRun.latency_ms.is_not(None),
        )
    )
    avg_latency_ms = float(avg_latency_raw) if avg_latency_raw is not None else None

    category_rows = (
        await session.execute(
            select(AgentRun.category, func.count(AgentRun.id))
            .where(AgentRun.created_at >= since)
            .group_by(AgentRun.category)
            .order_by(func.count(AgentRun.id).desc(), AgentRun.category.asc())
        )
    ).all()
    categories = [
        CategoryMetric(
            category=str(raw_category) if raw_category is not None else "non_classee",
            label=category_label(
                str(raw_category) if raw_category is not None else None
            ),
            count=int(count),
            share=(int(count) / total_runs) if total_runs else 0.0,
        )
        for raw_category, count in category_rows
    ]

    status_rows = (
        await session.execute(
            select(AgentRun.status, func.count(AgentRun.id))
            .where(AgentRun.created_at >= since)
            .group_by(AgentRun.status)
            .order_by(func.count(AgentRun.id).desc(), AgentRun.status.asc())
        )
    ).all()
    statuses = [
        StatusMetric(
            status=str(raw_status),
            label=status_label(str(raw_status)),
            count=int(count),
            share=(int(count) / total_runs) if total_runs else 0.0,
        )
        for raw_status, count in status_rows
    ]

    recent_rows = list(
        (
            await session.execute(
                select(AgentRun)
                .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
                .limit(12)
            )
        ).scalars()
    )
    recent_runs = [
        RecentRun(
            id=str(run.id),
            created_at=run.created_at,
            category=run.category,
            category_label=category_label(run.category),
            agent=run.assigned_agent,
            status=run.status,
            status_label=status_label(run.status),
            latency_ms=run.latency_ms,
            request_excerpt=(
                run.request_message_redacted[:120]
                + ("…" if len(run.request_message_redacted) > 120 else "")
            ),
            trace_id=run.trace_id,
        )
        for run in recent_rows
    ]

    return DashboardMetrics(
        days=days,
        since=since,
        total_runs=total_runs,
        autonomous_runs=autonomous_runs,
        autonomous_share=autonomous_share,
        pending_approvals=pending_approvals,
        oldest_pending_at=oldest_pending_at,
        guardrail_refusals=guardrail_refusals,
        avg_latency_ms=avg_latency_ms,
        categories=categories,
        statuses=statuses,
        recent_runs=recent_runs,
    )
