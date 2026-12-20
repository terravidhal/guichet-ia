"""Indexes for the web console dashboard and approval queue queries.

Revision ID: 0004_console_indexes
Revises: 0003_guardrails_trace
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004_console_indexes"
down_revision: str | None = "0003_guardrails_trace"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_agent_runs_created_at "
            "ON agent_runs (created_at)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_agent_runs_employee_created "
            "ON agent_runs (employee_id, created_at)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_approval_requests_status_created "
            "ON approval_requests (status, created_at)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "DROP INDEX CONCURRENTLY IF EXISTS ix_approval_requests_status_created"
        )
        op.execute(
            "DROP INDEX CONCURRENTLY IF EXISTS ix_agent_runs_employee_created"
        )
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_agent_runs_created_at")
