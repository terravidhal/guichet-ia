"""Agent runs, tool calls, human approvals and LangGraph checkpoints.

Revision ID: 0002_agents
Revises: 0001_initial
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_agents"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SEQUENCE IF NOT EXISTS ticket_number_seq START WITH 51")
    op.execute("CREATE SEQUENCE IF NOT EXISTS payment_number_seq START WITH 120")

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("employee_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("trace_id", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("assigned_agent", sa.String(length=40), nullable=True),
        sa.Column("priority", sa.String(length=2), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="running"),
        sa.Column("llm_mode", sa.String(length=10), nullable=False),
        sa.Column(
            "injection_detected",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("request_message_redacted", sa.Text(), nullable=False),
        sa.Column("answer_redacted", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "status IN ('running', 'waiting_approval', 'completed', 'rejected', "
            "'refused', 'escalated', 'clarification', 'failed')",
            name="ck_agent_runs_status",
        ),
    )
    op.create_index(
        "ix_agent_runs_conversation_created",
        "agent_runs",
        ["conversation_id", "created_at"],
    )
    op.create_index("ix_agent_runs_trace", "agent_runs", ["trace_id"])

    op.create_table(
        "tool_calls",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("tool_name", sa.String(length=60), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column(
            "args_redacted",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("args_hash", sa.String(length=64), nullable=False),
        sa.Column("result_redacted", postgresql.JSONB(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approval_requests.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "mode IN ('read', 'write_direct', 'write_sensitive')",
            name="ck_tool_calls_mode",
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'denied', 'error', 'pending_approval')",
            name="ck_tool_calls_status",
        ),
        sa.UniqueConstraint(
            "idempotency_key", name="ux_tool_calls_idempotency_key"
        ),
    )
    op.create_index(
        "ix_tool_calls_run_created", "tool_calls", ["run_id", "created_at"]
    )
    op.create_index("ix_tool_calls_approval", "tool_calls", ["approval_id"])

    op.add_column(
        "approval_requests", sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        "approval_requests",
        sa.Column("requested_by_email", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column(
            "required_approvals", sa.Integer(), nullable=False, server_default="1"
        ),
    )
    op.add_column(
        "approval_requests",
        sa.Column(
            "approvals_received", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "approval_requests",
        sa.Column("first_approved_by", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "approval_requests",
        sa.Column(
            "first_approved_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_approval_requests_run_id",
        "approval_requests",
        "agent_runs",
        ["run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "ux_approval_requests_idempotency_key",
        "approval_requests",
        ["idempotency_key"],
    )
    op.create_index("ix_approval_requests_run", "approval_requests", ["run_id"])
    op.create_check_constraint(
        "ck_approval_requests_required_approvals",
        "approval_requests",
        "required_approvals BETWEEN 1 AND 2",
    )
    op.create_check_constraint(
        "ck_approval_requests_approvals_received",
        "approval_requests",
        "approvals_received BETWEEN 0 AND required_approvals",
    )

    # Tables owned by langgraph-checkpoint-postgres (latest schema, version 9).
    op.execute("CREATE TABLE IF NOT EXISTS checkpoint_migrations (v INTEGER PRIMARY KEY)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS checkpoints (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            checkpoint_id TEXT NOT NULL,
            parent_checkpoint_id TEXT,
            type TEXT,
            checkpoint JSONB NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS checkpoint_blobs (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL,
            version TEXT NOT NULL,
            type TEXT NOT NULL,
            blob BYTEA,
            PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS checkpoint_writes (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            checkpoint_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            task_path TEXT NOT NULL DEFAULT '',
            idx INTEGER NOT NULL,
            channel TEXT NOT NULL,
            type TEXT,
            blob BYTEA NOT NULL,
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
        )
        """
    )
    op.execute(
        "INSERT INTO checkpoint_migrations (v) "
        "SELECT generate_series(0, 9) ON CONFLICT (v) DO NOTHING"
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS checkpoints_thread_id_idx "
            "ON checkpoints (thread_id)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS checkpoint_blobs_thread_id_idx "
            "ON checkpoint_blobs (thread_id)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS checkpoint_writes_thread_id_idx "
            "ON checkpoint_writes (thread_id)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS checkpoint_writes_thread_id_idx")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS checkpoint_blobs_thread_id_idx")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS checkpoints_thread_id_idx")
    op.execute("DROP TABLE IF EXISTS checkpoint_writes")
    op.execute("DROP TABLE IF EXISTS checkpoint_blobs")
    op.execute("DROP TABLE IF EXISTS checkpoints")
    op.execute("DROP TABLE IF EXISTS checkpoint_migrations")

    op.drop_constraint(
        "ck_approval_requests_approvals_received", "approval_requests", type_="check"
    )
    op.drop_constraint(
        "ck_approval_requests_required_approvals", "approval_requests", type_="check"
    )
    op.drop_index("ix_approval_requests_run", table_name="approval_requests")
    op.drop_constraint(
        "ux_approval_requests_idempotency_key",
        "approval_requests",
        type_="unique",
    )
    op.drop_constraint(
        "fk_approval_requests_run_id", "approval_requests", type_="foreignkey"
    )
    for column in (
        "first_approved_at",
        "first_approved_by",
        "approvals_received",
        "required_approvals",
        "idempotency_key",
        "requested_by_email",
        "run_id",
    ):
        op.drop_column("approval_requests", column)

    op.drop_index("ix_tool_calls_approval", table_name="tool_calls")
    op.drop_index("ix_tool_calls_run_created", table_name="tool_calls")
    op.drop_table("tool_calls")
    op.drop_index("ix_agent_runs_trace", table_name="agent_runs")
    op.drop_index("ix_agent_runs_conversation_created", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.execute("DROP SEQUENCE IF EXISTS payment_number_seq")
    op.execute("DROP SEQUENCE IF EXISTS ticket_number_seq")
