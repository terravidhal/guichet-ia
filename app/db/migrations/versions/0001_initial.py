"""Initial schema: demo CRM/ERP, auth, RAG, approvals, conversations, audit.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "agencies",
        sa.Column("id", sa.String(length=20), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("region", sa.String(length=100), nullable=False),
        sa.Column("extended_hours", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
    )

    op.create_table(
        "employees",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=40), nullable=False),
        sa.Column("agency_id", sa.String(length=20), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agency_id"], ["agencies.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("email", name="ux_employees_email"),
        sa.CheckConstraint(
            "role IN ('agent_support', 'agent_agence', 'responsable_agence', "
            "'superviseur_support', 'conformite', 'auditeur', 'admin')",
            name="ck_employees_role",
        ),
    )

    op.create_table(
        "clients",
        sa.Column("id", sa.String(length=20), primary_key=True),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("agency_id", sa.String(length=20), nullable=True),
        sa.Column("kyc_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("kyc_status", sa.String(length=20), nullable=False),
        sa.Column("account_status", sa.String(length=20), nullable=False),
        sa.Column("balance_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("iban_last4", sa.String(length=4), nullable=True),
        sa.Column("iban_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "daily_stake_limit_cents", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column("auto_exclusion_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "flags",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["agency_id"], ["agencies.id"], ondelete="SET NULL"),
        sa.CheckConstraint("kyc_level BETWEEN 0 AND 2", name="ck_clients_kyc_level"),
        sa.CheckConstraint(
            "account_status IN ('active', 'suspended', 'auto_excluded', 'closed')",
            name="ck_clients_account_status",
        ),
        sa.CheckConstraint("balance_cents >= 0", name="ck_clients_balance"),
    )

    op.create_table(
        "tickets",
        sa.Column("id", sa.String(length=30), primary_key=True),
        sa.Column("client_id", sa.String(length=20), nullable=False),
        sa.Column("agency_id", sa.String(length=20), nullable=True),
        sa.Column("channel", sa.String(length=30), nullable=False),
        sa.Column("created_by_role", sa.String(length=40), nullable=False),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=True),
        sa.Column("priority", sa.String(length=2), nullable=False, server_default="P3"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="nouveau"),
        sa.Column("assigned_agent", sa.String(length=60), nullable=True),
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
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["agency_id"], ["agencies.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "channel IN ('agence', 'chat_telephone', 'email', 'console')",
            name="ck_tickets_channel",
        ),
        sa.CheckConstraint(
            "priority IN ('P1', 'P2', 'P3', 'P4')", name="ck_tickets_priority"
        ),
        sa.CheckConstraint(
            "status IN ('nouveau', 'en_cours', 'en_attente_validation', "
            "'en_attente_client', 'escalade', 'resolu', 'clos')",
            name="ck_tickets_status",
        ),
    )
    op.create_index("ix_tickets_client_created", "tickets", ["client_id", "created_at"])
    op.create_index("ix_tickets_agency_created", "tickets", ["agency_id", "created_at"])
    op.create_index("ix_tickets_status_priority", "tickets", ["status", "priority"])

    op.create_table(
        "payments",
        sa.Column("id", sa.String(length=30), primary_key=True),
        sa.Column("client_id", sa.String(length=20), nullable=False),
        sa.Column("ticket_id", sa.String(length=30), nullable=True),
        sa.Column("bet_reference", sa.String(length=40), nullable=True),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("gross_cents", sa.BigInteger(), nullable=True),
        sa.Column("withholding_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("iban_last4", sa.String(length=4), nullable=True),
        sa.Column("reference", sa.String(length=300), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["ticket_id"], ["tickets.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "type IN ('deposit', 'withdrawal', 'win', 'refund')",
            name="ck_payments_type",
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'pending', 'processing', 'on_hold', "
            "'disputed', 'failed', 'rejected')",
            name="ck_payments_status",
        ),
        sa.CheckConstraint(
            "method IN ('card', 'cash_agency', 'sepa_transfer', 'cheque')",
            name="ck_payments_method",
        ),
        sa.CheckConstraint("amount_cents >= 0", name="ck_payments_amount"),
    )
    op.create_index("ix_payments_client_created", "payments", ["client_id", "created_at"])
    op.create_index("ix_payments_status", "payments", ["status"])

    op.create_table(
        "documents",
        sa.Column("id", sa.String(length=80), primary_key=True),
        sa.Column("version", sa.String(length=20), primary_key=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "tags",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'archived')", name="ck_documents_status"
        ),
    )
    op.create_index(
        "ux_documents_active_id",
        "documents",
        ["id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index("ix_documents_sha256", "documents", ["sha256"])

    op.create_table(
        "chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("document_id", sa.String(length=80), nullable=False),
        sa.Column("document_version", sa.String(length=20), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("section_path", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('french', content)", persisted=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["documents.id", "documents.version"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ux_chunks_document_ordinal",
        "chunks",
        ["document_id", "document_version", "ordinal"],
        unique=True,
    )
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_chunks_embedding_hnsw "
            "ON chunks USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_chunks_tsv_gin "
            "ON chunks USING gin (tsv)"
        )

    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("ticket_id", sa.String(length=30), nullable=True),
        sa.Column("client_id", sa.String(length=20), nullable=True),
        sa.Column("employee_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("channel", sa.String(length=30), nullable=False, server_default="console"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="open"),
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
        sa.ForeignKeyConstraint(["ticket_id"], ["tickets.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "status IN ('open', 'waiting_approval', 'closed')",
            name="ck_conversations_status",
        ),
    )

    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("author_type", sa.String(length=20), nullable=False),
        sa.Column("author_name", sa.String(length=100), nullable=True),
        sa.Column("content_redacted", sa.Text(), nullable=False),
        sa.Column("trace_id", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_conversation_messages_conversation_created",
        "conversation_messages",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("ticket_id", sa.String(length=30), nullable=True),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column(
            "proposed_args",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("args_hash", sa.String(length=64), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.String(length=255), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["ticket_id"], ["tickets.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'invalidated')",
            name="ck_approval_requests_status",
        ),
    )
    op.create_index(
        "ix_approval_requests_pending_expires",
        "approval_requests",
        ["expires_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index("ix_approval_requests_ticket", "approval_requests", ["ticket_id"])

    op.execute("CREATE SEQUENCE audit_event_id_seq")
    op.execute(
        """
        CREATE TABLE audit_events (
            id BIGINT NOT NULL DEFAULT nextval('audit_event_id_seq'),
            trace_id VARCHAR(32) NOT NULL,
            actor VARCHAR(255) NOT NULL,
            action VARCHAR(100) NOT NULL,
            subject_type VARCHAR(60) NOT NULL,
            subject_id VARCHAR(100) NOT NULL,
            payload_redacted JSONB NOT NULL DEFAULT '{}'::jsonb,
            prev_hash VARCHAR(64) NOT NULL,
            event_hash VARCHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (id, created_at)
        ) PARTITION BY RANGE (created_at)
        """
    )
    op.execute(
        "CREATE TABLE audit_events_2026_12 PARTITION OF audit_events "
        "FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00')"
    )
    op.execute(
        "CREATE TABLE audit_events_2027_01 PARTITION OF audit_events "
        "FOR VALUES FROM ('2027-01-01 00:00:00+00') TO ('2027-02-01 00:00:00+00')"
    )
    op.execute("CREATE TABLE audit_events_default PARTITION OF audit_events DEFAULT")
    op.create_index(
        "ix_audit_events_trace_created", "audit_events", ["trace_id", "created_at"]
    )
    op.create_index(
        "ix_audit_events_actor_created", "audit_events", ["actor", "created_at"]
    )
    op.execute(
        "CREATE INDEX ix_audit_events_created_brin ON audit_events USING brin (created_at)"
    )
    op.execute(
        """
        CREATE FUNCTION audit_events_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER audit_events_no_update_delete "
        "BEFORE UPDATE OR DELETE ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS audit_events")
    op.execute("DROP FUNCTION IF EXISTS audit_events_append_only()")
    op.execute("DROP SEQUENCE IF EXISTS audit_event_id_seq")
    op.drop_index("ix_approval_requests_ticket", table_name="approval_requests")
    op.drop_index(
        "ix_approval_requests_pending_expires", table_name="approval_requests"
    )
    op.drop_table("approval_requests")
    op.drop_index(
        "ix_conversation_messages_conversation_created",
        table_name="conversation_messages",
    )
    op.drop_table("conversation_messages")
    op.drop_table("conversations")
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_chunks_tsv_gin")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_chunks_embedding_hnsw")
    op.drop_index("ux_chunks_document_ordinal", table_name="chunks")
    op.drop_table("chunks")
    op.drop_index("ix_documents_sha256", table_name="documents")
    op.drop_index("ux_documents_active_id", table_name="documents")
    op.drop_table("documents")
    op.drop_index("ix_payments_status", table_name="payments")
    op.drop_index("ix_payments_client_created", table_name="payments")
    op.drop_table("payments")
    op.drop_index("ix_tickets_status_priority", table_name="tickets")
    op.drop_index("ix_tickets_agency_created", table_name="tickets")
    op.drop_index("ix_tickets_client_created", table_name="tickets")
    op.drop_table("tickets")
    op.drop_table("clients")
    op.drop_table("employees")
    op.drop_table("agencies")
