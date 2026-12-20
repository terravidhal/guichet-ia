"""Expand audit hash chains to 4096 shards for high concurrency logins/chat.

Revision ID: 0008_audit_chain_4096
Revises: 0007_audit_append_function
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008_audit_chain_4096"
down_revision: str | None = "0007_audit_append_function"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO audit_chain_heads (chain_id, prev_hash)
        SELECT g, repeat('0', 64)
        FROM generate_series(256, 4095) AS g
        ON CONFLICT (chain_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM audit_chain_heads WHERE chain_id >= 256")
