"""Typed state, categories and agent profiles for the Guichet IA graph."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypedDict


class Category(StrEnum):
    INFORMATION = "information"
    RECLAMATION = "reclamation"
    PAIEMENT_GAINS = "paiement_gains"
    COMPTE_IDENTITE = "compte_identite"
    JEU_RESPONSABLE = "jeu_responsable"
    HORS_SUJET = "hors_sujet"


class AgentName(StrEnum):
    FAQ = "agent_faq"
    RECLAMATIONS = "agent_reclamations"
    PAIEMENTS = "agent_paiements"
    COMPTE = "agent_compte"
    JEU_RESPONSABLE = "agent_jeu_responsable"


AGENT_BY_CATEGORY: dict[Category, AgentName | None] = {
    Category.INFORMATION: AgentName.FAQ,
    Category.RECLAMATION: AgentName.RECLAMATIONS,
    Category.PAIEMENT_GAINS: AgentName.PAIEMENTS,
    Category.COMPTE_IDENTITE: AgentName.COMPTE,
    Category.JEU_RESPONSABLE: AgentName.JEU_RESPONSABLE,
    Category.HORS_SUJET: None,
}

AGENT_TOOL_PROFILES: dict[AgentName, frozenset[str]] = {
    AgentName.FAQ: frozenset(),
    AgentName.RECLAMATIONS: frozenset(
        {
            "search_client",
            "create_ticket",
            "get_ticket",
            "get_payment_status",
            "update_ticket",
            "propose_refund",
            "propose_goodwill_credit",
        }
    ),
    AgentName.PAIEMENTS: frozenset(
        {
            "get_ticket",
            "search_client",
            "get_payment_status",
            "update_ticket",
            "propose_refund",
            "propose_goodwill_credit",
        }
    ),
    AgentName.COMPTE: frozenset(
        {
            "get_ticket",
            "search_client",
            "get_payment_status",
            "update_ticket",
            "propose_account_unblock",
        }
    ),
    AgentName.JEU_RESPONSABLE: frozenset(
        {
            "get_ticket",
            "search_client",
            "update_ticket",
            "activate_auto_exclusion",
        }
    ),
}

SENSITIVE_TOOLS: frozenset[str] = frozenset(
    {"propose_refund", "propose_goodwill_credit", "propose_account_unblock"}
)


@dataclass(frozen=True, slots=True)
class AgentActor:
    id: uuid.UUID
    email: str
    role: str
    agency_id: str | None
    scopes: frozenset[str]


class AgentState(TypedDict, total=False):
    run_id: str
    conversation_id: str
    run_persisted: bool
    trace_id: str
    employee_id: str
    employee_email: str
    employee_role: str
    employee_agency_id: str | None
    scopes: list[str]
    message: str
    history: list[dict[str, str]]
    ticket_id: str | None
    client_id: str | None
    injection_detected: bool
    pii_types_masked: list[str]
    manipulation_reasons: list[str]
    gambling_support: bool
    input_tokens: int
    output_tokens: int
    category: str | None
    confidence: float
    assigned_agent: str | None
    priority: str
    needs_clarification: bool
    clarification_question: str | None
    rag_answer: str
    citations: list[str]
    sources: list[dict[str, Any]]
    rag_refused: bool
    tool_history: list[dict[str, Any]]
    tool_calls_count: int
    iterations: int
    draft_answer: str
    proposed_action: dict[str, Any] | None
    approval_id: str | None
    approval_status: str | None
    action_result: dict[str, Any] | None
    final_status: str
    answer: str
    error: str | None
