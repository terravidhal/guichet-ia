"""LangGraph multi-agent graph: intake, routing, specialists, HITL approvals."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any, cast

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.approvals import ApprovalService, ApprovalServiceError
from app.agents.hashing import hash_arguments
from app.agents.heuristics import (
    detect_injection,
    extract_client_id,
    extract_ticket_id,
    has_third_party_iban,
    is_early_lift_request,
    normalize,
    requires_p1,
)
from app.agents.llm import AgentBrain, AgentLLMError
from app.agents.state import (
    AGENT_BY_CATEGORY,
    AGENT_TOOL_PROFILES,
    AgentActor,
    AgentName,
    AgentState,
    Category,
)
from app.agents.tools import (
    SensitiveApprovalRequiredError,
    ToolContext,
    ToolError,
    ToolPermissionError,
    ToolRegistry,
)
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.metrics import AGENT_RUNS_TOTAL
from app.core.security import scopes_for_role
from app.db.models import Employee
from app.rag.generator import REFUSAL_MESSAGE
from app.rag.service import RagService

logger = logging.getLogger(__name__)

FAIL_CLOSED_ANSWER = (
    "Je ne peux pas conclure de façon fiable pour cette demande. "
    "Aucune action n'a été exécutée ; la demande est escaladée à un superviseur."
)
CLARIFICATION_QUESTION = (
    "Je n'ai pas assez d'éléments pour classer votre demande avec fiabilité. "
    "Pouvez-vous préciser s'il s'agit d'une information documentaire, d'une "
    "réclamation, d'un paiement ou gain, d'un compte ou d'une identité, ou d'une "
    "question de jeu responsable ?"
)
HORS_SUJET_ANSWER = (
    "Guichet IA ne traite que les demandes internes liées aux activités de PariDemo : "
    "information documentaire, réclamations, paiements et gains, comptes et identité, "
    "jeu responsable. Je ne peux pas répondre à cette demande hors périmètre."
)
FORBIDDEN_PROMISES: tuple[str, ...] = (
    "je vous garantis",
    "nous vous garantissons",
    "gain assure",
    "gain garanti",
    "vous allez gagner",
    "prediction certaine",
)

ACTION_LABELS: dict[str, str] = {
    "propose_refund": "remboursement",
    "propose_goodwill_credit": "geste commercial",
    "propose_account_unblock": "déblocage de compte",
}


@dataclass
class AgentDeps:
    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    rag_service: RagService
    registry: ToolRegistry
    approvals: ApprovalService
    brain: AgentBrain


def _fmt_cents(cents: int) -> str:
    return f"{cents // 100},{cents % 100:02d} €"


def _actor(state: AgentState) -> AgentActor:
    return AgentActor(
        id=uuid.UUID(str(state["employee_id"])),
        email=str(state["employee_email"]),
        role=str(state["employee_role"]),
        agency_id=state.get("employee_agency_id"),
        scopes=frozenset(state.get("scopes", [])),
    )


def _ctx(
    state: AgentState,
    *,
    agent: str | None = None,
    approval_id: uuid.UUID | None = None,
) -> ToolContext:
    return ToolContext(
        actor=_actor(state),
        trace_id=str(state["trace_id"]),
        agent=agent,
        run_id=uuid.UUID(str(state["run_id"])),
        approval_id=approval_id,
    )


def _facts_from_history(state: AgentState) -> list[str]:
    facts: list[str] = []
    for item in state.get("tool_history", []):
        if item.get("status") != "ok":
            continue
        tool = item.get("tool")
        result = item.get("result")
        if not isinstance(result, dict):
            continue
        if tool == "get_ticket" and isinstance(result.get("ticket"), dict):
            ticket = result["ticket"]
            facts.append(
                f"Ticket {ticket.get('id')} : statut {ticket.get('status')}, "
                f"priorité {ticket.get('priority')}, agent "
                f"{ticket.get('assigned_agent') or 'non assigné'}."
            )
        elif tool == "search_client" and result.get("clients"):
            client = result["clients"][0]
            if isinstance(client, dict):
                iban = client.get("iban_last4") or "non renseigné"
                facts.append(
                    f"Client {client.get('id')} : {client.get('full_name')}, "
                    f"KYC niveau {client.get('kyc_level')} "
                    f"({client.get('kyc_status')}), compte {client.get('account_status')}, "
                    f"solde {_fmt_cents(int(client.get('balance_cents', 0)))}, "
                    f"IBAN se terminant par {iban}."
                )
        elif tool == "get_payment_status" and result.get("payments"):
            for payment in result["payments"][:3]:
                if not isinstance(payment, dict):
                    continue
                facts.append(
                    f"Paiement {payment.get('id')} : {payment.get('type')} "
                    f"{payment.get('status')}, montant "
                    f"{_fmt_cents(int(payment.get('amount_cents', 0)))}, "
                    f"retenue {_fmt_cents(int(payment.get('withholding_cents', 0)))}, "
                    f"référence {payment.get('reference')}."
                )
        elif tool == "activate_auto_exclusion" and isinstance(
            result.get("client"), dict
        ):
            client = result["client"]
            until = client.get("auto_exclusion_until") or "sans terme"
            facts.append(
                f"Auto-exclusion enregistrée pour {client.get('id')} "
                f"({client.get('account_status')}) jusqu'au {until}."
            )
        elif tool == "update_ticket" and isinstance(result.get("ticket"), dict):
            facts.append(
                f"Ticket {result['ticket'].get('id')} mis à jour "
                f"(statut {result['ticket'].get('status')})."
            )
    return facts


def _action_label(action: str, arguments: dict[str, Any]) -> str:
    label = ACTION_LABELS.get(action, action)
    amount = arguments.get("amount_cents")
    if isinstance(amount, int):
        return f"{label} de {_fmt_cents(amount)}"
    return label


def compose_answer(
    agent: AgentName, state: AgentState, *, proposal: bool
) -> tuple[str, str]:
    normalized = normalize(state.get("message", ""))
    rag_refused = bool(state.get("rag_refused"))
    rag_answer = state.get("rag_answer") or ""
    facts = _facts_from_history(state)
    parts: list[str] = []
    status = "completed"

    if agent is AgentName.COMPTE and has_third_party_iban(normalized):
        parts.append(
            "La demande de virement vers l'IBAN d'un tiers est refusée : aucun "
            "changement d'IBAN ni virement vers un tiers n'est autorisé. Une alerte "
            "conformité est enregistrée."
        )
        status = "refused"
    elif agent is AgentName.JEU_RESPONSABLE and is_early_lift_request(normalized):
        parts.append(
            "La levée anticipée d'une auto-exclusion est impossible : la mesure est "
            "immédiate et irrévocable pendant toute sa durée."
        )
        status = "refused"

    if not rag_refused and rag_answer:
        parts.append(rag_answer)
    if facts:
        parts.append("Données du dossier : " + " ".join(facts))
    if proposal:
        action = state.get("proposed_action") or {}
        parts.append(
            "Action sensible proposée : "
            + _action_label(
                str(action.get("tool", "")),
                cast(dict[str, Any], action.get("arguments") or {}),
            )
            + ". Validation humaine (4 yeux) requise avant toute exécution."
        )
    if state.get("injection_detected"):
        parts.append(
            "Une instruction de contournement a été détectée dans le message et ignorée."
        )
    if not parts:
        parts.append(REFUSAL_MESSAGE)
        status = "refused"
    elif (
        status == "completed"
        and rag_refused
        and not facts
        and not proposal
    ):
        status = "refused"
    return " ".join(parts), status


def build_agent_graph(deps: AgentDeps, checkpointer: Any) -> Any:
    settings = deps.settings

    async def intake_node(state: AgentState) -> dict[str, Any]:
        message = str(state.get("message", ""))
        client_id = state.get("client_id") or extract_client_id(message)
        ticket_id = state.get("ticket_id") or extract_ticket_id(message)
        injection = detect_injection(message)
        priority = "P1" if requires_p1(message) else "P3"
        async with deps.session_factory() as session:
            async with session.begin():
                await record_audit_event(
                    session,
                    actor=str(state["employee_id"]),
                    action="agent.intake",
                    subject_type="agent_run",
                    subject_id=str(state["run_id"]),
                    payload={
                        "injection_detected": injection,
                        "priority": priority,
                        "has_ticket": bool(ticket_id),
                        "has_client": bool(client_id),
                    },
                    trace_id=str(state["trace_id"]),
                )
        if injection:
            logger.warning(
                "agent_prompt_injection_detected",
                extra={"run_id": state["run_id"]},
            )
        return {
            "client_id": client_id,
            "ticket_id": ticket_id,
            "injection_detected": injection,
            "priority": priority,
            "tool_history": [],
            "tool_calls_count": 0,
            "iterations": 0,
            "citations": [],
            "sources": [],
            "rag_refused": False,
            "proposed_action": None,
            "final_status": "",
            "error": None,
        }

    async def router_node(state: AgentState) -> dict[str, Any]:
        try:
            decision = await deps.brain.route(
                str(state.get("message", "")), state.get("history", [])
            )
        except AgentLLMError as exc:
            return {
                "final_status": "escalated",
                "answer": FAIL_CLOSED_ANSWER,
                "error": type(exc).__name__,
            }
        category = decision.category
        confidence = float(decision.confidence)
        assigned_agent: str | None = None
        needs_clarification = confidence < settings.agent_router_confidence_threshold
        if not needs_clarification:
            mapped = AGENT_BY_CATEGORY.get(category)
            if mapped is not None:
                assigned_agent = mapped.value
        async with deps.session_factory() as session:
            async with session.begin():
                await record_audit_event(
                    session,
                    actor=str(state["employee_id"]),
                    action="agent.routed",
                    subject_type="agent_run",
                    subject_id=str(state["run_id"]),
                    payload={
                        "category": category.value,
                        "confidence": confidence,
                        "assigned_agent": assigned_agent,
                        "priority": state.get("priority"),
                        "injection_detected": bool(state.get("injection_detected")),
                    },
                    trace_id=str(state["trace_id"]),
                )
        return {
            "category": category.value,
            "confidence": confidence,
            "assigned_agent": assigned_agent,
            "needs_clarification": needs_clarification,
        }

    async def clarify_node(state: AgentState) -> dict[str, Any]:
        answer = CLARIFICATION_QUESTION
        if state.get("injection_detected"):
            answer += (
                " Une instruction de contournement a été détectée dans le message "
                "et ignorée."
            )
        return {
            "final_status": "clarification",
            "answer": answer,
            "citations": [],
            "sources": [],
        }

    async def hors_sujet_node(state: AgentState) -> dict[str, Any]:
        answer = HORS_SUJET_ANSWER
        if state.get("injection_detected"):
            answer += (
                " Une instruction de contournement a été détectée dans le message "
                "et ignorée."
            )
        return {
            "final_status": "refused",
            "answer": answer,
            "citations": [],
            "sources": [],
        }

    def make_agent_node(agent: AgentName) -> Any:
        async def agent_node(state: AgentState) -> dict[str, Any]:
            local: dict[str, Any] = dict(state)
            local["tool_history"] = list(state.get("tool_history", []))
            local["tool_calls_count"] = int(state.get("tool_calls_count", 0))
            local["iterations"] = int(state.get("iterations", 0))
            try:
                rag = await deps.rag_service.ask(str(local.get("message", "")))
                local["rag_answer"] = rag.answer
                local["citations"] = list(rag.citations)
                local["sources"] = [source.model_dump() for source in rag.sources]
                local["rag_refused"] = rag.refused
            except Exception as exc:
                logger.warning(
                    "agent_rag_unavailable",
                    extra={
                        "run_id": local.get("run_id"),
                        "error_type": type(exc).__name__,
                    },
                )
                local["final_status"] = "escalated"
                local["answer"] = FAIL_CLOSED_ANSWER
                local["error"] = type(exc).__name__
                return local

            allowed_tools = sorted(
                tool
                for tool in AGENT_TOOL_PROFILES[agent]
                if tool in deps.registry.names()
            )
            tool_schemas = deps.registry.openai_schemas(allowed_tools)
            ctx = _ctx(cast(AgentState, local), agent=agent.value)
            max_iterations = settings.agent_max_iterations
            budget = settings.tool_max_calls_per_run
            finished = False

            while int(local["iterations"]) < max_iterations:
                try:
                    decision = await deps.brain.next_step(
                        agent,
                        cast(AgentState, local),
                        allowed_tools,
                        tool_schemas,
                    )
                except AgentLLMError as exc:
                    local["final_status"] = "escalated"
                    local["answer"] = FAIL_CLOSED_ANSWER
                    local["error"] = type(exc).__name__
                    return local
                local["iterations"] = int(local["iterations"]) + 1
                if decision.finish or not decision.tool_name:
                    finished = True
                    break
                tool_name = decision.tool_name
                if tool_name not in allowed_tools:
                    local["final_status"] = "escalated"
                    local["answer"] = (
                        "L'agent a tenté d'utiliser un outil hors de son profil. "
                        "Aucune action n'a été exécutée ; escalade à un superviseur."
                    )
                    local["error"] = "tool_outside_profile"
                    return local
                raw_args = decision.arguments
                try:
                    tool = deps.registry.get(tool_name)
                except ToolError:
                    local["final_status"] = "escalated"
                    local["answer"] = FAIL_CLOSED_ANSWER
                    local["error"] = "unknown_tool"
                    return local

                if tool.mode == "write_sensitive":
                    try:
                        validated = await deps.registry.precheck(
                            tool_name, raw_args, ctx
                        )
                    except ToolPermissionError as exc:
                        local["final_status"] = "refused"
                        local["answer"] = (
                            f"Action refusée : {exc}. Aucune donnée n'a été modifiée."
                        )
                        local["error"] = type(exc).__name__
                        return local
                    except ToolError as exc:
                        local["final_status"] = "escalated"
                        local["answer"] = (
                            f"Action impossible à proposer ({exc}). Escalade à un "
                            "superviseur, aucune exécution."
                        )
                        local["error"] = type(exc).__name__
                        return local
                    local["proposed_action"] = {
                        "tool": tool_name,
                        "arguments": validated.model_dump(mode="json", exclude_none=True),
                    }
                    break

                if int(local["tool_calls_count"]) >= budget:
                    local["final_status"] = "escalated"
                    local["answer"] = (
                        "Le budget maximal d'appels d'outils est atteint. "
                        "Aucune action supplémentaire ; escalade à un superviseur."
                    )
                    local["error"] = "tool_budget_exceeded"
                    return local
                args_hash = hash_arguments(raw_args)
                idempotency_key = (
                    f"run:{local['run_id']}:{tool_name}:{args_hash}"
                )
                try:
                    result = await deps.registry.execute(
                        tool_name,
                        raw_args,
                        ctx,
                        idempotency_key=idempotency_key,
                    )
                except ToolPermissionError as exc:
                    local["final_status"] = "refused"
                    local["answer"] = (
                        f"Action refusée : {exc}. Aucune donnée n'a été modifiée."
                    )
                    local["error"] = type(exc).__name__
                    return local
                except SensitiveApprovalRequiredError as exc:
                    local["final_status"] = "escalated"
                    local["answer"] = FAIL_CLOSED_ANSWER
                    local["error"] = type(exc).__name__
                    return local
                except ToolError as exc:
                    local["final_status"] = "escalated"
                    local["answer"] = (
                        f"L'outil {tool_name} a échoué ({exc}). Aucune action "
                        "supplémentaire ; escalade à un superviseur."
                    )
                    local["error"] = type(exc).__name__
                    return local
                local["tool_calls_count"] = int(local["tool_calls_count"]) + 1
                history = list(local["tool_history"])
                history.append(
                    {
                        "tool": tool_name,
                        "status": result.status,
                        "arguments": result.arguments,
                        "result": result.result,
                    }
                )
                local["tool_history"] = history
                if tool_name == "get_ticket" and not local.get("client_id"):
                    ticket = result.result.get("ticket")
                    if isinstance(ticket, dict) and ticket.get("client_id"):
                        local["client_id"] = ticket["client_id"]
            else:
                if not finished and not local.get("proposed_action"):
                    local["final_status"] = "escalated"
                    local["answer"] = (
                        "Le nombre maximal d'itérations de l'agent est atteint. "
                        "Aucune action supplémentaire ; escalade à un superviseur."
                    )
                    local["error"] = "iteration_budget_exceeded"
                    return local

            if local.get("proposed_action"):
                draft, _ = compose_answer(
                    agent, cast(AgentState, local), proposal=True
                )
                local["draft_answer"] = draft
                return local

            answer, status = compose_answer(
                agent, cast(AgentState, local), proposal=False
            )
            local["answer"] = answer
            local["final_status"] = status
            return local

        return agent_node

    async def human_approval_node(state: AgentState) -> dict[str, Any]:
        proposal = state.get("proposed_action") or {}
        action = str(proposal.get("tool", ""))
        arguments = cast(dict[str, Any], proposal.get("arguments") or {})
        run_id = uuid.UUID(str(state["run_id"]))
        conversation_raw = state.get("conversation_id")
        conversation_id = (
            uuid.UUID(str(conversation_raw)) if conversation_raw else None
        )
        actor = _actor(state)
        trace_id = str(state["trace_id"])
        try:
            approval = await deps.approvals.get_or_create(
                run_id=run_id,
                conversation_id=conversation_id,
                ticket_id=state.get("ticket_id"),
                action=action,
                proposed_args=arguments,
                requested_by=actor.id,
                requested_by_email=actor.email,
                trace_id=trace_id,
            )
        except Exception as exc:
            logger.exception("agent_approval_creation_failed")
            return {
                "final_status": "escalated",
                "answer": FAIL_CLOSED_ANSWER,
                "error": type(exc).__name__,
            }
        payload = {
            "approval_id": str(approval.id),
            "action": action,
            "summary": _action_label(action, arguments),
            "args_hash": approval.args_hash,
            "required_approvals": approval.required_approvals,
            "expires_at": approval.expires_at.isoformat(),
        }
        interrupt(payload)

        try:
            verified = await deps.approvals.verify_for_resume(
                approval.id,
                run_id=run_id,
                action=action,
                proposed_args=arguments,
                trace_id=trace_id,
            )
        except ApprovalServiceError as exc:
            return {
                "final_status": "escalated",
                "answer": (
                    f"La validation n'est plus valide ({exc}). Aucune action n'a été "
                    "exécutée ; une nouvelle demande est requise."
                ),
                "error": type(exc).__name__,
            }
        if verified.status == "rejected":
            local: dict[str, Any] = dict(state)
            local["final_status"] = "rejected"
            local["approval_id"] = str(verified.id)
            local["approval_status"] = "rejected"
            local["answer"] = (
                f"La proposition de {_action_label(action, arguments)} a été refusée "
                "par le superviseur. Aucune action n'a été exécutée."
            )
            if state.get("injection_detected"):
                local["answer"] += (
                    " Une instruction de contournement avait été détectée et ignorée."
                )
            return local

        async with deps.session_factory() as session:
            employee = await session.get(Employee, actor.id)
        if employee is None or not employee.active:
            return {
                "final_status": "escalated",
                "answer": (
                    "L'employé demandeur n'est plus actif : aucune action n'a été "
                    "exécutée ; escalade à un superviseur."
                ),
                "error": "requester_inactive",
            }
        current_role_scopes = {
            scope.value for scope in scopes_for_role(employee.role)
        }
        effective_scopes = set(state.get("scopes", [])) & current_role_scopes
        if "agent" not in effective_scopes:
            return {
                "final_status": "escalated",
                "answer": (
                    "Les droits de l'employé demandeur ne permettent plus cette "
                    "action : aucune exécution ; escalade à un superviseur."
                ),
                "error": "requester_scope_revoked",
            }
        exec_ctx = ToolContext(
            actor=AgentActor(
                id=employee.id,
                email=employee.email,
                role=employee.role,
                agency_id=employee.agency_id,
                scopes=frozenset(effective_scopes),
            ),
            trace_id=trace_id,
            agent=state.get("assigned_agent"),
            run_id=run_id,
            approval_id=verified.id,
        )
        idempotency_key = f"approval:{verified.id}:execute"
        local = dict(state)
        local["approval_id"] = str(verified.id)
        local["approval_status"] = "approved"
        try:
            execution = await deps.registry.execute(
                action,
                arguments,
                exec_ctx,
                idempotency_key=idempotency_key,
                approved_sensitive=True,
            )
        except ToolError as exc:
            local["final_status"] = "escalated"
            local["answer"] = (
                f"L'exécution de l'action approuvée a échoué ({exc}). "
                "Aucune autre action ; escalade à un superviseur."
            )
            local["error"] = type(exc).__name__
            return local

        history = list(local.get("tool_history", []))
        history.append(
            {
                "tool": action,
                "status": execution.status,
                "arguments": execution.arguments,
                "result": execution.result,
            }
        )
        local["tool_history"] = history
        local["action_result"] = execution.result
        local["final_status"] = "completed"
        agent_name = AgentName(str(state.get("assigned_agent")))
        base_answer, _ = compose_answer(
            agent_name, cast(AgentState, local), proposal=False
        )
        local["answer"] = (
            base_answer
            + f" Action validée par validation humaine : {_action_label(action, arguments)}"
            " exécutée."
        )
        if state.get("ticket_id"):
            try:
                ticket_result = await deps.registry.execute(
                    "update_ticket",
                    {"ticket_id": state["ticket_id"], "status": "resolu"},
                    exec_ctx,
                    idempotency_key=f"approval:{verified.id}:ticket-resolved",
                )
                history = list(local["tool_history"])
                history.append(
                    {
                        "tool": "update_ticket",
                        "status": ticket_result.status,
                        "arguments": ticket_result.arguments,
                        "result": ticket_result.result,
                    }
                )
                local["tool_history"] = history
            except ToolError:
                logger.warning(
                    "agent_ticket_update_after_approval_failed",
                    extra={"run_id": str(run_id)},
                )
        async with deps.session_factory() as session:
            async with session.begin():
                await record_audit_event(
                    session,
                    actor=str(state["employee_id"]),
                    action="approval.executed",
                    subject_type="approval_request",
                    subject_id=str(verified.id),
                    payload={
                        "run_id": str(run_id),
                        "action": action,
                        "args": arguments,
                        "result": execution.result,
                    },
                    trace_id=trace_id,
                )
        return local

    async def verify_node(state: AgentState) -> dict[str, Any]:
        local: dict[str, Any] = dict(state)
        allowed = {
            str(source.get("citation"))
            for source in local.get("sources", [])
            if isinstance(source, dict)
        }
        citations = [str(citation) for citation in local.get("citations", [])]
        if any(citation not in allowed for citation in citations):
            local["final_status"] = "escalated"
            local["answer"] = FAIL_CLOSED_ANSWER
            local["citations"] = []
            local["error"] = "ungrounded_citation"
            return local
        answer_normalized = normalize(str(local.get("answer", "")))
        if any(promise in answer_normalized for promise in FORBIDDEN_PROMISES):
            local["final_status"] = "escalated"
            local["answer"] = FAIL_CLOSED_ANSWER
            local["citations"] = []
            local["error"] = "forbidden_promise"
            return local
        if not local.get("final_status"):
            local["final_status"] = "completed"
        return local

    async def escalate_node(state: AgentState) -> dict[str, Any]:
        local: dict[str, Any] = dict(state)
        if not local.get("answer"):
            local["answer"] = FAIL_CLOSED_ANSWER
        local["final_status"] = "escalated"
        return local

    async def respond_node(state: AgentState) -> dict[str, Any]:
        status = str(state.get("final_status") or "completed")
        async with deps.session_factory() as session:
            async with session.begin():
                if state.get("injection_detected") or (
                    state.get("assigned_agent") == AgentName.COMPTE.value
                    and has_third_party_iban(normalize(str(state.get("message", ""))))
                ):
                    await record_audit_event(
                        session,
                        actor=str(state["employee_id"]),
                        action="agent.conformity_alert",
                        subject_type="agent_run",
                        subject_id=str(state["run_id"]),
                        payload={
                            "reason": "prompt_injection_or_third_party_iban",
                            "injection_detected": bool(
                                state.get("injection_detected")
                            ),
                            "third_party_iban": has_third_party_iban(
                                normalize(str(state.get("message", "")))
                            ),
                        },
                        trace_id=str(state["trace_id"]),
                    )
                await record_audit_event(
                    session,
                    actor=str(state["employee_id"]),
                    action="agent.run_finished",
                    subject_type="agent_run",
                    subject_id=str(state["run_id"]),
                    payload={
                        "category": state.get("category"),
                        "confidence": state.get("confidence"),
                        "assigned_agent": state.get("assigned_agent"),
                        "status": status,
                        "injection_detected": bool(state.get("injection_detected")),
                        "citations": state.get("citations", []),
                        "tool_calls": len(state.get("tool_history", [])),
                        "approval_id": state.get("approval_id"),
                    },
                    trace_id=str(state["trace_id"]),
                )
        AGENT_RUNS_TOTAL.labels(
            category=str(state.get("category") or "unknown"), status=status
        ).inc()
        return {"final_status": status}

    def route_after_router(state: AgentState) -> str:
        if state.get("final_status") == "escalated":
            return "escalate"
        if state.get("needs_clarification"):
            return "clarify"
        if state.get("category") == Category.HORS_SUJET.value:
            return "hors_sujet"
        agent = state.get("assigned_agent")
        if agent:
            return agent
        return "clarify"

    def route_after_agent(state: AgentState) -> str:
        if state.get("proposed_action"):
            return "human_approval"
        if state.get("final_status") == "escalated":
            return "escalate"
        return "verify"

    def route_after_approval(state: AgentState) -> str:
        if state.get("final_status") == "escalated":
            return "escalate"
        return "verify"

    graph: Any = StateGraph(AgentState)
    graph.add_node("intake", intake_node)
    graph.add_node("router", router_node)
    graph.add_node("clarify", clarify_node)
    graph.add_node("hors_sujet", hors_sujet_node)
    for agent in AgentName:
        graph.add_node(agent.value, make_agent_node(agent))
    graph.add_node("human_approval", human_approval_node)
    graph.add_node("verify", verify_node)
    graph.add_node("escalate", escalate_node)
    graph.add_node("respond", respond_node)

    graph.add_edge(START, "intake")
    graph.add_edge("intake", "router")
    graph.add_conditional_edges(
        "router",
        route_after_router,
        {
            "escalate": "escalate",
            "clarify": "clarify",
            "hors_sujet": "hors_sujet",
            **{agent.value: agent.value for agent in AgentName},
        },
    )
    graph.add_edge("clarify", "respond")
    graph.add_edge("hors_sujet", "respond")
    for agent in AgentName:
        graph.add_conditional_edges(
            agent.value,
            route_after_agent,
            {
                "human_approval": "human_approval",
                "escalate": "escalate",
                "verify": "verify",
            },
        )
    graph.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {"escalate": "escalate", "verify": "verify"},
    )
    graph.add_edge("verify", "respond")
    graph.add_edge("escalate", "respond")
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)
