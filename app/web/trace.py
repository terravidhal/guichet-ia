"""Trace view assembly: ordered audit steps with durations and safe summaries."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AgentRun, ApprovalRequest, AuditEvent, Employee
from app.web.labels import action_label, format_cents, format_duration_ms, status_label


@dataclass(frozen=True, slots=True)
class TraceStep:
    index: int
    created_at: datetime
    action: str
    label: str
    actor: str
    duration: str
    tokens: str | None
    summary: str
    tone: str
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TraceView:
    run: AgentRun
    steps: list[TraceStep]
    approval: ApprovalRequest | None
    requester: str


def _extract_duration(payload: dict[str, Any]) -> float | None:
    for key in ("duration_ms", "latency_ms"):
        value = payload.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _step_tone(action: str, payload: dict[str, Any]) -> str:
    if action in {"guardrail.off_topic"}:
        return "danger"
    if action == "guardrail.output" and payload.get("blocked") is True:
        return "danger"
    if action == "tool.denied":
        return "danger"
    if action.startswith("approval."):
        if action in {"approval.rejected", "approval.expired", "approval.invalidated"}:
            return "danger"
        if action in {"approval.approved", "approval.executed"}:
            return "success"
        return "warning"
    if action.startswith("tool."):
        return "info"
    if action in {"guardrail.input", "guardrail.output", "retrieval.search"}:
        return "muted"
    return "info"


def _step_summary(action: str, payload: dict[str, Any]) -> str:
    parts: list[str] = []
    if action == "guardrail.input":
        if payload.get("injection_detected"):
            parts.append("Manipulation détectée et ignorée")
        if payload.get("pii_masked"):
            parts.append("Données personnelles masquées")
        if payload.get("gambling_support"):
            parts.append("Signal de jeu problématique")
        parts.append(f"Priorité {payload.get('priority', 'P3')}")
    elif action == "agent.routed":
        parts.append(f"Catégorie {payload.get('category', '—')}")
        confidence = payload.get("confidence")
        if isinstance(confidence, (int, float)):
            parts.append(f"Confiance {confidence:.0%}")
        if payload.get("assigned_agent"):
            parts.append(f"Agent {payload['assigned_agent']}")
    elif action == "retrieval.search":
        if payload.get("refused"):
            parts.append("Aucun passage pertinent (refus)")
        else:
            parts.append(f"{payload.get('passages', 0)} passage(s)")
        if payload.get("cached"):
            parts.append("cache Redis")
        if payload.get("retrieval_duration_ms") is not None:
            parts.append(
                "récupération "
                + format_duration_ms(
                    float(payload["retrieval_duration_ms"])
                    if isinstance(payload["retrieval_duration_ms"], (int, float))
                    else None
                )
            )
    elif action.startswith("tool.") or action == "tool.denied":
        tool_name = payload.get("tool") or action.removeprefix("tool.")
        parts.append(f"Outil {tool_name}")
        if payload.get("mode"):
            parts.append(str(payload["mode"]))
        if payload.get("reason"):
            parts.append(f"Motif : {payload['reason']}")
    elif action == "guardrail.output":
        phase = "avant validation" if payload.get("phase") == "pre_approval" else "réponse"
        parts.append(f"Phase {phase}")
        if payload.get("blocked"):
            violations = payload.get("violations")
            detail = ", ".join(str(item) for item in violations) if isinstance(
                violations, list
            ) else "non précisé"
            parts.append(f"Bloqué ({detail})")
        else:
            parts.append("Conforme")
        if payload.get("help_appended"):
            parts.append("Message d'aide ajouté")
    elif action == "approval.requested":
        parts.append(str(payload.get("action", "")))
        args = payload.get("args")
        if isinstance(args, dict):
            amount = args.get("amount_cents")
            if isinstance(amount, int):
                parts.append(format_cents(amount))
            elif args.get("client_id"):
                parts.append(f"Client {args['client_id']}")
            elif args.get("ticket_id"):
                parts.append(f"Ticket {args['ticket_id']}")
        required = payload.get("required_approvals")
        if isinstance(required, int):
            parts.append(f"{required} validation(s) requise(s)")
    elif action in {"approval.approved", "approval.rejected"}:
        parts.append(str(payload.get("action", "")))
        if payload.get("reason"):
            parts.append(f"Motif : {payload['reason']}")
    elif action == "approval.executed":
        parts.append(str(payload.get("action", "")))
        parts.append("Action exécutée une seule fois")
    elif action == "agent.response":
        parts.append(f"Statut {status_label(str(payload.get('status', '')))}")
        if payload.get("error"):
            parts.append(f"Erreur {payload['error']}")
        if payload.get("injection_detected"):
            parts.append("Injection signalée")
    elif action == "agent.run_finished":
        parts.append(f"Statut {status_label(str(payload.get('status', '')))}")
        if payload.get("approval_id"):
            parts.append("Approbation liée")
    elif action == "guardrail.off_topic":
        parts.append("Demande hors périmètre refusée")
    elif action == "agent.conformity_alert":
        parts.append("Alerte enregistrée pour le service conformité")
    return " · ".join(part for part in parts if part)


def _tokens(payload: dict[str, Any]) -> str | None:
    input_tokens = payload.get("input_tokens")
    output_tokens = payload.get("output_tokens")
    if isinstance(input_tokens, int) or isinstance(output_tokens, int):
        return f"{int(input_tokens or 0)} entrée / {int(output_tokens or 0)} sortie"
    return None


def _actor_label(
    actor: str, employees: dict[str, Employee], requester_id: uuid.UUID | None
) -> str:
    if actor == "system":
        return "Système"
    if actor == "anonymous":
        return "Anonyme"
    employee = employees.get(actor)
    if employee is not None:
        if requester_id is not None and employee.id == requester_id:
            return f"{employee.full_name} (demandeur)"
        return f"{employee.full_name} ({employee.role})"
    return f"Acteur {actor[:8]}"


def _employee_uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


async def load_trace_view(
    session: AsyncSession, run: AgentRun
) -> TraceView:
    events = list(
        (
            await session.execute(
                select(AuditEvent)
                .where(AuditEvent.trace_id == run.trace_id)
                .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
                .limit(500)
            )
        ).scalars()
    )
    actor_ids = {
        parsed
        for parsed in (_employee_uuid(event.actor) for event in events)
        if parsed is not None
    }
    if run.employee_id is not None:
        actor_ids.add(run.employee_id)
    employees: dict[str, Employee] = {}
    if actor_ids:
        rows = list(
            (
                await session.execute(
                    select(Employee).where(Employee.id.in_(actor_ids))
                )
            ).scalars()
        )
        employees = {str(employee.id): employee for employee in rows}

    approval = await session.scalar(
        select(ApprovalRequest)
        .where(ApprovalRequest.run_id == run.id)
        .order_by(ApprovalRequest.created_at.desc())
        .limit(1)
    )

    steps: list[TraceStep] = []
    for index, event in enumerate(events, start=1):
        payload = dict(event.payload_redacted)
        steps.append(
            TraceStep(
                index=index,
                created_at=event.created_at,
                action=event.action,
                label=action_label(event.action),
                actor=_actor_label(event.actor, employees, run.employee_id),
                duration=format_duration_ms(_extract_duration(payload)),
                tokens=_tokens(payload),
                summary=_step_summary(event.action, payload),
                tone=_step_tone(event.action, payload),
                payload=payload,
            )
        )
    requester_label = (
        _actor_label(str(run.employee_id), employees, run.employee_id)
        if run.employee_id is not None
        else "Système"
    )
    return TraceView(
        run=run,
        steps=steps,
        approval=approval,
        requester=requester_label,
    )
