"""Pydantic schemas for the /chat and /approvals API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import ApprovalRequest
from app.rag.schemas import SourceView


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None
    ticket_id: str | None = Field(default=None, max_length=30)
    client_id: str | None = Field(default=None, max_length=20)


class ApprovalView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    ticket_id: str | None
    action: str
    proposed_args: dict[str, Any]
    args_hash: str
    requested_by: str
    requested_by_email: str | None
    status: str
    required_approvals: int
    approvals_received: int
    first_approved_by: str | None
    first_approved_at: datetime | None
    decided_by: str | None
    reason: str | None
    expires_at: datetime
    decided_at: datetime | None
    created_at: datetime

    @classmethod
    def from_model(cls, approval: ApprovalRequest) -> ApprovalView:
        return cls.model_validate(approval)


class ToolHistoryView(BaseModel):
    tool: str
    status: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    run_id: uuid.UUID
    trace_id: str
    status: Literal[
        "completed",
        "waiting_approval",
        "clarification",
        "refused",
        "rejected",
        "escalated",
    ]
    answer: str
    citations: list[str]
    sources: list[SourceView]
    category: str | None
    confidence: float | None
    agent: str | None
    priority: str | None
    injection_detected: bool
    approval: ApprovalView | None = None
    actions: list[ToolHistoryView] = Field(default_factory=list)
    llm_mode: str


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=500)


class ApprovalDecisionResponse(BaseModel):
    approval: ApprovalView
    final: bool
    already_decided: bool
    chat: ChatResponse | None = None


class ApprovalListResponse(BaseModel):
    items: list[ApprovalView]
    count: int
