"""Sharded audit hash chains: remove the global advisory-lock bottleneck.

Revision ID: 0005_audit_chain_shards
Revises: 0004_console_indexes
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_audit_chain_shards"
down_revision: str | None = "0004_console_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column(
            "chain_id",
            sa.SmallInteger(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_table(
        "audit_chain_heads",
        sa.Column("chain_id", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("prev_hash", sa.String(length=64), nullable=False),
        sa.Column("last_event_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.execute(
        """
        INSERT INTO audit_chain_heads (chain_id, prev_hash)
        SELECT g, repeat('0', 64)
        FROM generate_series(0, 63) AS g
        """
    )
    op.execute(
        """
        UPDATE audit_chain_heads
        SET prev_hash = COALESCE(
            (
                SELECT event_hash
                FROM audit_events
                ORDER BY created_at DESC, id DESC
                LIMIT 1
            ),
            repeat('0', 64)
        ),
        last_event_id = (
            SELECT id
            FROM audit_events
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        )
        WHERE chain_id = 0
        """
    )
    # PostgreSQL refuses CONCURRENTLY on a partitioned parent; the parent index
    # is created in a short transaction (child partitions inherit it).
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_audit_events_chain_id "
        "ON audit_events (chain_id, id)"
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_payments_ticket_created "
            "ON payments (ticket_id, created_at DESC)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_payments_bet_reference "
            "ON payments (bet_reference) WHERE bet_reference IS NOT NULL"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_clients_email "
            "ON clients (email)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_clients_email")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_payments_bet_reference")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_payments_ticket_created")
    op.execute("DROP INDEX IF EXISTS ix_audit_events_chain_id")
    op.drop_table("audit_chain_heads")
    op.drop_column("audit_events", "chain_id")
