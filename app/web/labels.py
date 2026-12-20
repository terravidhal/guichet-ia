"""French display labels shared by the internal web console templates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

# PariDemo is a fictitious Central African operator: display times in local time (UTC+1, no DST).
LOCAL_TZ = timezone(timedelta(hours=1))

CATEGORY_LABELS: dict[str, str] = {
    "information": "Information documentaire",
    "reclamation": "Réclamation",
    "paiement_gains": "Paiements et gains",
    "compte_identite": "Compte et identité",
    "jeu_responsable": "Jeu responsable",
    "hors_sujet": "Hors sujet",
}

AGENT_LABELS: dict[str, str] = {
    "agent_faq": "Agent information",
    "agent_reclamations": "Agent réclamations",
    "agent_paiements": "Agent paiements et gains",
    "agent_compte": "Agent comptes et identité",
    "agent_jeu_responsable": "Agent jeu responsable",
}

STATUS_LABELS: dict[str, str] = {
    "running": "En cours",
    "waiting_approval": "Attend un superviseur",
    "completed": "Terminée",
    "rejected": "Refusée par le superviseur",
    "refused": "Refusée",
    "escalated": "Escaladée",
    "clarification": "Clarification demandée",
    "failed": "Échouée",
    "pending": "En attente",
    "approved": "Approuvée",
    "rejected_approval": "Rejetée",
    "expired": "Expirée",
    "invalidated": "Invalidée",
    "ok": "Succès",
    "denied": "Refusée",
    "error": "Erreur",
    "pending_approval": "En attente de validation",
}

STATUS_TONES: dict[str, str] = {
    "completed": "success",
    "approved": "success",
    "ok": "success",
    "waiting_approval": "warning",
    "pending": "warning",
    "pending_approval": "warning",
    "clarification": "info",
    "rejected": "danger",
    "rejected_approval": "danger",
    "refused": "danger",
    "denied": "danger",
    "escalated": "danger",
    "failed": "danger",
    "error": "danger",
    "expired": "muted",
    "invalidated": "muted",
    "running": "info",
}

APPROVAL_STATUS_LABELS: dict[str, str] = {
    "pending": "Attend un superviseur",
    "approved": "Approuvée",
    "rejected": "Refusée",
    "expired": "Expirée",
    "invalidated": "Invalidée",
}

ACTION_LABELS: dict[str, str] = {
    "propose_refund": "remboursement",
    "propose_goodwill_credit": "geste commercial",
    "propose_account_unblock": "déblocage de compte",
    "guardrail.input": "Contrôle d'entrée (PII, injection)",
    "agent.intake": "Prise en charge de la demande",
    "agent.routed": "Routage vers l'agent spécialisé",
    "retrieval.search": "Recherche documentaire (RAG)",
    "tool.denied": "Appel d'outil refusé",
    "guardrail.output": "Contrôle de sortie (ancrage, PII)",
    "guardrail.off_topic": "Refus hors sujet",
    "approval.requested": "Demande d'approbation humaine",
    "approval.approved": "Approbation du superviseur",
    "approval.rejected": "Refus du superviseur",
    "approval.first_approved": "Première approbation (double validation)",
    "approval.expired": "Approbation expirée",
    "approval.invalidated": "Approbation invalidée",
    "approval.executed": "Exécution de l'action approuvée",
    "agent.conformity_alert": "Alerte conformité",
    "agent.run_finished": "Fin de traitement",
    "agent.response": "Réponse enregistrée",
    "auth.login_failed": "Échec de connexion",
    "auth.login_succeeded": "Connexion réussie",
}


def category_label(category: str | None) -> str:
    if not category:
        return "Non classée"
    return CATEGORY_LABELS.get(category, category)


def agent_label(agent: str | None) -> str:
    if not agent:
        return "Aucun agent"
    return AGENT_LABELS.get(agent, agent)


def status_label(status: str | None) -> str:
    if not status:
        return "Inconnu"
    return STATUS_LABELS.get(status, status)


def approval_status_label(status: str) -> str:
    return APPROVAL_STATUS_LABELS.get(status, status)


def status_tone(status: str | None) -> str:
    return STATUS_TONES.get(status or "", "muted")


def action_label(action: str | None) -> str:
    if not action:
        return "Étape"
    if action.startswith("tool."):
        return f"Appel d'outil — {action.removeprefix('tool.')}"
    return ACTION_LABELS.get(action, action)


def format_cents(cents: int) -> str:
    whole = round(cents / 100)
    return f"{whole:,}".replace(",", " ") + " FCFA"


def approval_action_label(action: str, args: dict[str, Any]) -> str:
    base = ACTION_LABELS.get(action, action)
    amount = args.get("amount_cents")
    label = f"{base} de {format_cents(amount)}" if isinstance(amount, int) else base
    return label[:1].upper() + label[1:]


def format_duration_ms(value: float | int | None) -> str:
    if value is None:
        return "—"
    milliseconds = float(value)
    if milliseconds >= 1000:
        return f"{milliseconds / 1000:.2f} s"
    if milliseconds >= 10:
        return f"{milliseconds:.0f} ms"
    return f"{milliseconds:.1f} ms"


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return "—"
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(LOCAL_TZ).strftime("%d/%m/%Y à %H:%M:%S")


def format_datetime_short(value: datetime | None) -> str:
    if value is None:
        return "—"
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(LOCAL_TZ).strftime("%d/%m %H:%M")
