"""Relational model for Guichet IA (PostgreSQL + pgvector)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    region: Mapped[str] = mapped_column(String(100), nullable=False)
    extended_hours: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")

    employees: Mapped[list[Employee]] = relationship(back_populates="agency")
    clients: Mapped[list[Client]] = relationship(back_populates="agency")


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint(
            "role IN ('agent_support', 'agent_agence', 'responsable_agence', "
            "'superviseur_support', 'conformite', 'auditeur', 'admin')",
            name="ck_employees_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    agency_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("agencies.id", ondelete="SET NULL"), nullable=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    agency: Mapped[Agency | None] = relationship(back_populates="employees")


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        CheckConstraint("kyc_level BETWEEN 0 AND 2", name="ck_clients_kyc_level"),
        CheckConstraint(
            "account_status IN ('active', 'suspended', 'auto_excluded', 'closed')",
            name="ck_clients_account_status",
        ),
        CheckConstraint("balance_cents >= 0", name="ck_clients_balance"),
    )

    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    agency_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("agencies.id", ondelete="SET NULL"), nullable=True
    )
    kyc_level: Mapped[int] = mapped_column(nullable=False, default=0)
    kyc_status: Mapped[str] = mapped_column(String(20), nullable=False)
    account_status: Mapped[str] = mapped_column(String(20), nullable=False)
    balance_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    iban_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    iban_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    daily_stake_limit_cents: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    auto_exclusion_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    flags: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    agency: Mapped[Agency | None] = relationship(back_populates="clients")
    tickets: Mapped[list[Ticket]] = relationship(back_populates="client")
    payments: Mapped[list[Payment]] = relationship(back_populates="client")


class Ticket(Base):
    """A request deposited by an employee on behalf of a client (demo CRM)."""

    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint(
            "channel IN ('agence', 'chat_telephone', 'email', 'console')",
            name="ck_tickets_channel",
        ),
        CheckConstraint(
            "priority IN ('P1', 'P2', 'P3', 'P4')", name="ck_tickets_priority"
        ),
        CheckConstraint(
            "status IN ('nouveau', 'en_cours', 'en_attente_validation', "
            "'en_attente_client', 'escalade', 'resolu', 'clos')",
            name="ck_tickets_status",
        ),
        Index("ix_tickets_client_created", "client_id", "created_at"),
        Index("ix_tickets_agency_created", "agency_id", "created_at"),
        Index("ix_tickets_status_priority", "status", "priority"),
    )

    id: Mapped[str] = mapped_column(String(30), primary_key=True)
    client_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False
    )
    agency_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("agencies.id", ondelete="SET NULL"), nullable=True
    )
    channel: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by_role: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    priority: Mapped[str] = mapped_column(String(2), nullable=False, default="P3")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="nouveau")
    assigned_agent: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    client: Mapped[Client] = relationship(back_populates="tickets")
    payments: Mapped[list[Payment]] = relationship(back_populates="ticket")


class Payment(Base):
    """Payment operation from the demo ERP."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(
            "type IN ('deposit', 'withdrawal', 'win', 'refund')",
            name="ck_payments_type",
        ),
        CheckConstraint(
            "status IN ('completed', 'pending', 'processing', 'on_hold', "
            "'disputed', 'failed', 'rejected')",
            name="ck_payments_status",
        ),
        CheckConstraint(
            "method IN ('card', 'cash_agency', 'bank_transfer', 'cheque')",
            name="ck_payments_method",
        ),
        CheckConstraint("amount_cents >= 0", name="ck_payments_amount"),
        Index("ix_payments_client_created", "client_id", "created_at"),
        Index("ix_payments_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(30), primary_key=True)
    client_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False
    )
    ticket_id: Mapped[str | None] = mapped_column(
        String(30), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    bet_reference: Mapped[str | None] = mapped_column(String(40), nullable=True)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    gross_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    withholding_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="XAF")
    iban_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    reference: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )

    client: Mapped[Client] = relationship(back_populates="payments")
    ticket: Mapped[Ticket | None] = relationship(back_populates="payments")


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'active', 'archived')", name="ck_documents_status"
        ),
        Index(
            "ux_documents_active_id",
            "id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_documents_sha256", "sha256"),
    )

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    version: Mapped[str] = mapped_column(String(20), primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    tags: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )

    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["documents.id", "documents.version"],
            ondelete="CASCADE",
        ),
        Index(
            "ux_chunks_document_ordinal",
            "document_id",
            "document_version",
            "ordinal",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[str] = mapped_column(String(80), nullable=False)
    document_version: Mapped[str] = mapped_column(String(20), nullable=False)
    ordinal: Mapped[int] = mapped_column(nullable=False)
    section_path: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('french', content)", persisted=True),
        nullable=False,
    )

    document: Mapped[Document] = relationship(back_populates="chunks")


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'waiting_approval', 'closed')",
            name="ck_conversations_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ticket_id: Mapped[str | None] = mapped_column(
        String(30), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    client_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("clients.id", ondelete="SET NULL"), nullable=True
    )
    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    channel: Mapped[str] = mapped_column(String(30), nullable=False, default="console")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    messages: Mapped[list[ConversationMessage]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        Index("ix_conversation_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    author_type: Mapped[str] = mapped_column(String(20), nullable=False)
    author_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    content_redacted: Mapped[str] = mapped_column(Text, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'invalidated')",
            name="ck_approval_requests_status",
        ),
        CheckConstraint(
            "required_approvals BETWEEN 1 AND 2",
            name="ck_approval_requests_required_approvals",
        ),
        CheckConstraint(
            "approvals_received BETWEEN 0 AND required_approvals",
            name="ck_approval_requests_approvals_received",
        ),
        Index(
            "ix_approval_requests_pending_expires",
            "expires_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_approval_requests_ticket", "ticket_id"),
        Index("ix_approval_requests_run", "run_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ticket_id: Mapped[str | None] = mapped_column(
        String(30), ForeignKey("tickets.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    proposed_args: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    args_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(200), nullable=True, unique=True
    )
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    required_approvals: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    approvals_received: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    first_approved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class AuditEvent(Base):
    """Append-only audit log, partitioned monthly by created_at in PostgreSQL."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=False,
        server_default=text("nextval('audit_event_id_seq')"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        primary_key=True,
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )
    trace_id: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(60), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_redacted: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    chain_id: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditChainHead(Base):
    """Per-shard head of the hash chain: row lock replaces a global lock."""

    __tablename__ = "audit_chain_heads"

    chain_id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False
    )
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    last_event_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class AuditChainAnchor(Base):
    """Last hash purged for a shard, so retention drops keep chains verifiable."""

    __tablename__ = "audit_chain_anchors"

    chain_id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False
    )
    last_event_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'waiting_approval', 'completed', 'rejected', "
            "'refused', 'escalated', 'clarification', 'failed')",
            name="ck_agent_runs_status",
        ),
        Index("ix_agent_runs_conversation_created", "conversation_id", "created_at"),
        Index("ix_agent_runs_trace", "trace_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("employees.id", ondelete="SET NULL"),
        nullable=True,
    )
    trace_id: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    assigned_agent: Mapped[str | None] = mapped_column(String(40), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(2), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="running")
    llm_mode: Mapped[str] = mapped_column(String(10), nullable=False)
    injection_detected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    request_message_redacted: Mapped[str] = mapped_column(Text, nullable=False)
    answer_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('read', 'write_direct', 'write_sensitive')",
            name="ck_tool_calls_mode",
        ),
        CheckConstraint(
            "status IN ('ok', 'denied', 'error', 'pending_approval')",
            name="ck_tool_calls_status",
        ),
        Index("ix_tool_calls_run_created", "run_id", "created_at"),
        Index("ix_tool_calls_approval", "approval_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approval_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    tool_name: Mapped[str] = mapped_column(String(60), nullable=False)
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    args_redacted: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    args_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_redacted: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(
        String(200), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
