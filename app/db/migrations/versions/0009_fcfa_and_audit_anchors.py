"""FCFA currency defaults/bank transfers and audit retention anchors.

Revision ID: 0009_fcfa_and_audit_anchors
Revises: 0008_audit_chain_4096
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_fcfa_and_audit_anchors"
down_revision: str | None = "0008_audit_chain_4096"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_chain_anchors",
        sa.Column("chain_id", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("last_event_id", sa.BigInteger(), nullable=False),
        sa.Column("last_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.execute("ALTER TABLE payments ALTER COLUMN currency SET DEFAULT 'XAF'")
    op.execute("UPDATE payments SET currency = 'XAF' WHERE currency = 'EUR'")
    op.execute(
        """
        DO $$
        DECLARE constraint_row record;
        BEGIN
            FOR constraint_row IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'payments'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) LIKE '%method%'
            LOOP
                EXECUTE format(
                    'ALTER TABLE payments DROP CONSTRAINT %I', constraint_row.conname
                );
            END LOOP;
        END $$
        """
    )
    op.execute("UPDATE payments SET method = 'bank_transfer' WHERE method = 'sepa_transfer'")
    op.execute(
        "ALTER TABLE payments ADD CONSTRAINT ck_payments_method "
        "CHECK (method IN ('card', 'cash_agency', 'bank_transfer', 'cheque'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE payments DROP CONSTRAINT IF EXISTS ck_payments_method")
    op.execute("UPDATE payments SET method = 'sepa_transfer' WHERE method = 'bank_transfer'")
    op.execute(
        "ALTER TABLE payments ADD CONSTRAINT ck_payments_method "
        "CHECK (method IN ('card', 'cash_agency', 'sepa_transfer', 'cheque'))"
    )
    op.execute("UPDATE payments SET currency = 'EUR' WHERE currency = 'XAF'")
    op.execute("ALTER TABLE payments ALTER COLUMN currency SET DEFAULT 'EUR'")
    op.drop_table("audit_chain_anchors")
