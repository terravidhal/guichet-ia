"""Human approval workflow: 4-eyes, thresholds, expiry and args hash checks."""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.hashing import hash_arguments
from app.agents.state import AgentActor
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.metrics import AGENT_APPROVALS_TOTAL
from app.db.models import ApprovalRequest, utcnow

logger = logging.getLogger(__name__)

ApprovalDecision = Literal["approved", "rejected"]


class ApprovalError(Exception):
    """Base class for approval workflow failures."""


class ApprovalNotFoundError(ApprovalError):
    pass


class ApprovalForbiddenError(ApprovalError):
    pass


class ApprovalExpiredError(ApprovalError):
    pass


class ApprovalConflictError(ApprovalError):
    pass


ApprovalServiceError = ApprovalError


@dataclass(frozen=True, slots=True)
class ApprovalOutcome:
    approval: ApprovalRequest
    final: bool
    already_decided: bool = False


def required_approvals_for(action: str, args: dict[str, Any]) -> int:
    if action == "propose_refund":
        amount = int(args.get("amount_cents", 0))
        if amount > 75_000_000:
            return 2
    return 1


def allowed_approver_roles(
    action: str, args: dict[str, Any], stage: int
) -> frozenset[str]:
    if action == "propose_refund":
        amount = int(args.get("amount_cents", 0))
        if amount <= 7_500_000:
            return frozenset({"responsable_agence", "superviseur_support", "conformite"})
        if amount <= 75_000_000:
            return frozenset({"superviseur_support", "conformite"})
        if stage == 0:
            return frozenset({"superviseur_support"})
        return frozenset({"conformite"})
    if action == "propose_goodwill_credit":
        return frozenset({"responsable_agence", "superviseur_support", "conformite"})
    if action == "propose_account_unblock":
        return frozenset({"superviseur_support", "conformite"})
    return frozenset({"superviseur_support", "conformite"})


class ApprovalService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory

    async def get_or_create(
        self,
        *,
        run_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        ticket_id: str | None,
        action: str,
        proposed_args: dict[str, Any],
        requested_by: uuid.UUID,
        requested_by_email: str,
        trace_id: str,
    ) -> ApprovalRequest:
        started = time.perf_counter()
        args_hash = hash_arguments(proposed_args)
        idempotency_key = f"{run_id}:{action}:{args_hash}"
        now = utcnow()
        async with self._session_factory() as session:
            async with session.begin():
                existing = await session.scalar(
                    select(ApprovalRequest).where(
                        ApprovalRequest.idempotency_key == idempotency_key
                    )
                )
                if existing is not None:
                    return existing
                approval = ApprovalRequest(
                    id=uuid.uuid4(),
                    ticket_id=ticket_id,
                    conversation_id=conversation_id,
                    run_id=run_id,
                    action=action,
                    proposed_args=proposed_args,
                    args_hash=args_hash,
                    idempotency_key=idempotency_key,
                    requested_by=str(requested_by),
                    requested_by_email=requested_by_email,
                    status="pending",
                    required_approvals=required_approvals_for(action, proposed_args),
                    approvals_received=0,
                    expires_at=now
                    + timedelta(hours=self._settings.approval_ttl_hours),
                    created_at=now,
                )
                session.add(approval)
                await session.flush()
                await record_audit_event(
                    session,
                    actor=str(requested_by),
                    action="approval.requested",
                    subject_type="approval_request",
                    subject_id=str(approval.id),
                    payload={
                        "run_id": str(run_id),
                        "action": action,
                        "args": proposed_args,
                        "args_hash": args_hash,
                        "required_approvals": approval.required_approvals,
                        "expires_at": approval.expires_at.isoformat(),
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    },
                    trace_id=trace_id,
                )
                return approval

    async def get(self, approval_id: uuid.UUID) -> ApprovalRequest:
        async with self._session_factory() as session:
            approval = await session.get(ApprovalRequest, approval_id)
        if approval is None:
            raise ApprovalNotFoundError("Demande d'approbation introuvable")
        return approval

    async def list(
        self, *, status: str | None = None, limit: int = 50
    ) -> list[ApprovalRequest]:
        bounded_limit = max(1, min(limit, 100))
        async with self._session_factory() as session:
            query = select(ApprovalRequest)
            if status is not None:
                query = query.where(ApprovalRequest.status == status)
            result = await session.execute(
                query.order_by(ApprovalRequest.created_at.desc()).limit(bounded_limit)
            )
            return list(result.scalars())

    async def decide(
        self,
        approval_id: uuid.UUID,
        *,
        approver: AgentActor,
        decision: ApprovalDecision,
        reason: str | None,
        trace_id: str,
    ) -> ApprovalOutcome:
        if "superviseur" not in approver.scopes:
            raise ApprovalForbiddenError(
                "Le scope OAuth2 superviseur est requis pour décider"
            )
        started = time.perf_counter()
        now = utcnow()
        async with self._session_factory() as session:
            approval = await session.scalar(
                select(ApprovalRequest)
                .where(ApprovalRequest.id == approval_id)
                .with_for_update()
            )
            if approval is None:
                raise ApprovalNotFoundError("Demande d'approbation introuvable")
            expected_final_status = (
                "approved" if decision == "approved" else "rejected"
            )
            if approval.status != "pending":
                if approval.status == expected_final_status and (
                    decision == "rejected"
                    or approval.approvals_received >= approval.required_approvals
                ):
                    await session.commit()
                    return ApprovalOutcome(
                        approval=approval, final=True, already_decided=True
                    )
                await session.rollback()
                if approval.status == "expired":
                    raise ApprovalExpiredError("Approbation expirée")
                if approval.status == "invalidated":
                    raise ApprovalConflictError(
                        "Approbation invalidée : arguments modifiés"
                    )
                raise ApprovalConflictError(
                    f"Approbation déjà traitée ({approval.status})"
                )

            if hash_arguments(approval.proposed_args) != approval.args_hash:
                approval.status = "invalidated"
                approval.decided_at = now
                await record_audit_event(
                    session,
                    actor=str(approver.id),
                    action="approval.invalidated",
                    subject_type="approval_request",
                    subject_id=str(approval.id),
                    payload={
                        "reason": "args_hash_mismatch",
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    },
                    trace_id=trace_id,
                )
                await session.commit()
                raise ApprovalConflictError(
                    "Arguments modifiés depuis la proposition : approbation invalidée"
                )

            expires_at = approval.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=now.tzinfo)
            if now >= expires_at:
                approval.status = "expired"
                approval.decided_at = now
                await record_audit_event(
                    session,
                    actor=str(approver.id),
                    action="approval.expired",
                    subject_type="approval_request",
                    subject_id=str(approval.id),
                    payload={
                        "expires_at": approval.expires_at.isoformat(),
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    },
                    trace_id=trace_id,
                )
                await session.commit()
                raise ApprovalExpiredError(
                    "Approbation expirée : une nouvelle proposition est requise"
                )

            if str(approver.id) == approval.requested_by or (
                approval.requested_by_email
                and approver.email.lower() == approval.requested_by_email.lower()
            ):
                await session.rollback()
                raise ApprovalForbiddenError(
                    "Le demandeur ne peut pas approuver sa propre proposition"
                )

            stage = approval.approvals_received
            allowed_roles = allowed_approver_roles(
                approval.action, approval.proposed_args, stage
            )
            if approver.role not in allowed_roles:
                await session.rollback()
                raise ApprovalForbiddenError(
                    "Rôle non habilité pour cette approbation"
                )
            if stage > 0 and str(approver.id) == approval.first_approved_by:
                await session.rollback()
                raise ApprovalForbiddenError(
                    "Deux approbateurs distincts sont requis"
                )

            if decision == "rejected":
                approval.status = "rejected"
                approval.decided_by = str(approver.id)
                approval.decided_at = now
                approval.reason = reason
                await record_audit_event(
                    session,
                    actor=str(approver.id),
                    action="approval.rejected",
                    subject_type="approval_request",
                    subject_id=str(approval.id),
                    payload={
                        "run_id": str(approval.run_id) if approval.run_id else None,
                        "action": approval.action,
                        "args_hash": approval.args_hash,
                        "reason": reason,
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    },
                    trace_id=trace_id,
                )
                await session.commit()
                AGENT_APPROVALS_TOTAL.labels(
                    action=approval.action, decision="rejected"
                ).inc()
                return ApprovalOutcome(approval=approval, final=True)

            if stage == 0 and approval.required_approvals == 2:
                approval.approvals_received = 1
                approval.first_approved_by = str(approver.id)
                approval.first_approved_at = now
                approval.reason = reason
                await record_audit_event(
                    session,
                    actor=str(approver.id),
                    action="approval.first_approved",
                    subject_type="approval_request",
                    subject_id=str(approval.id),
                    payload={
                        "run_id": str(approval.run_id) if approval.run_id else None,
                        "action": approval.action,
                        "args_hash": approval.args_hash,
                        "stage": 1,
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    },
                    trace_id=trace_id,
                )
                await session.commit()
                return ApprovalOutcome(approval=approval, final=False)

            approval.approvals_received = stage + 1
            approval.status = "approved"
            approval.decided_by = str(approver.id)
            approval.decided_at = now
            approval.reason = reason
            await record_audit_event(
                session,
                actor=str(approver.id),
                action="approval.approved",
                subject_type="approval_request",
                subject_id=str(approval.id),
                payload={
                    "run_id": str(approval.run_id) if approval.run_id else None,
                    "action": approval.action,
                    "args_hash": approval.args_hash,
                    "approvals_received": approval.approvals_received,
                    "required_approvals": approval.required_approvals,
                    "reason": reason,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                },
                trace_id=trace_id,
            )
            await session.commit()
            AGENT_APPROVALS_TOTAL.labels(
                action=approval.action, decision="approved"
            ).inc()
            return ApprovalOutcome(approval=approval, final=True)

    async def verify_for_resume(
        self,
        approval_id: uuid.UUID,
        *,
        run_id: uuid.UUID,
        action: str,
        proposed_args: dict[str, Any],
        trace_id: str,
    ) -> ApprovalRequest:
        async with self._session_factory() as session:
            approval = await session.scalar(
                select(ApprovalRequest)
                .where(ApprovalRequest.id == approval_id)
                .with_for_update()
            )
            if approval is None:
                raise ApprovalNotFoundError("Demande d'approbation introuvable")
            if approval.run_id != run_id or approval.action != action:
                await session.rollback()
                raise ApprovalConflictError(
                    "Approbation incohérente avec l'exécution du graphe"
                )
            expected_hash = hash_arguments(proposed_args)
            if (
                expected_hash != approval.args_hash
                or hash_arguments(approval.proposed_args) != approval.args_hash
            ):
                approval.status = "invalidated"
                await record_audit_event(
                    session,
                    actor="system",
                    action="approval.invalidated",
                    subject_type="approval_request",
                    subject_id=str(approval.id),
                    payload={
                        "reason": "args_hash_mismatch",
                        "expected_hash": expected_hash,
                        "stored_hash": approval.args_hash,
                    },
                    trace_id=trace_id,
                )
                await session.commit()
                raise ApprovalConflictError(
                    "Arguments modifiés : approbation invalidée"
                )
            if approval.status == "rejected":
                await session.commit()
                return approval
            if (
                approval.status != "approved"
                or approval.approvals_received < approval.required_approvals
            ):
                await session.rollback()
                raise ApprovalConflictError(
                    "Approbation non valide pour l'exécution"
                )
            await session.commit()
            return approval

