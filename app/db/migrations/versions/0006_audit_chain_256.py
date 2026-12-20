"""Expand audit hash chains to 256 shards for high concurrency.

Revision ID: 0006_audit_chain_256
Revises: 0005_audit_chain_shards
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_audit_chain_256"
down_revision: str | None = "0005_audit_chain_shards"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO audit_chain_heads (chain_id, prev_hash)
        SELECT g, repeat('0', 64)
        FROM generate_series(64, 255) AS g
        ON CONFLICT (chain_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM audit_chain_heads WHERE chain_id >= 64")
