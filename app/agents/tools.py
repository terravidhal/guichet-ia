"""Typed business tools with Pydantic schemas, RBAC scopes and idempotency."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.hashing import hash_arguments
from app.agents.state import (
    AGENT_TOOL_PROFILES,
    SENSITIVE_TOOLS,
    AgentActor,
    AgentName,
)
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.metrics import AGENT_TOOL_CALLS_TOTAL
from app.db.models import Client, Payment, Ticket, ToolCall, utcnow
from app.guardrails.redaction import redact_mapping

logger = logging.getLogger(__name__)

TICKET_STATUSES = (
    "nouveau",
    "en_cours",
    "en_attente_validation",
    "en_attente_client",
    "escalade",
    "resolu",
    "clos",
)
RESTRICTED_AGENCY_ROLES: frozenset[str] = frozenset(
    {"agent_agence", "responsable_agence"}
)


class ToolError(Exception):
    """Base class for expected tool failures."""


class ToolNotFoundError(ToolError):
    pass


class ToolValidationError(ToolError):
    pass


class ToolPermissionError(ToolError):
    pass


class ToolBusinessRuleError(ToolError):
    pass


class ToolIdempotencyConflictError(ToolError):
    pass


class SensitiveApprovalRequiredError(ToolError):
    pass


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SearchClientArgs(_StrictModel):
    client_id: str | None = Field(default=None, pattern=r"^C-\d{6}$")
    email: str | None = Field(default=None, min_length=5, max_length=255)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _require_criterion(self) -> SearchClientArgs:
        if not (self.client_id or self.email or self.last_name):
            raise ValueError("Au moins un critère de recherche est requis")
        return self


class GetTicketArgs(_StrictModel):
    ticket_id: str = Field(pattern=r"^T-\d{4}-\d{4}$")


class CreateTicketArgs(_StrictModel):
    client_id: str = Field(pattern=r"^C-\d{6}$")
    subject: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=3, max_length=4000)
    category: str = Field(default="information", min_length=2, max_length=60)
    priority: Literal["P1", "P2", "P3", "P4"] = "P3"
    agency_id: str | None = Field(default=None, max_length=20)
    assigned_agent: str | None = Field(default=None, max_length=60)


class UpdateTicketArgs(_StrictModel):
    ticket_id: str = Field(pattern=r"^T-\d{4}-\d{4}$")
    subject: str | None = Field(default=None, min_length=3, max_length=300)
    body: str | None = Field(default=None, min_length=3, max_length=4000)
    category: str | None = Field(default=None, min_length=2, max_length=60)
    priority: Literal["P1", "P2", "P3", "P4"] | None = None
    status: Literal[
        "nouveau",
        "en_cours",
        "en_attente_validation",
        "en_attente_client",
        "escalade",
        "resolu",
        "clos",
    ] | None = None
    assigned_agent: str | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _require_change(self) -> UpdateTicketArgs:
        if not (self.model_fields_set - {"ticket_id"}):
            raise ValueError("Au moins un champ à mettre à jour est requis")
        return self


class GetPaymentStatusArgs(_StrictModel):
    payment_id: str | None = Field(default=None, pattern=r"^P-\d{4}-\d{6}$")
    ticket_id: str | None = Field(default=None, pattern=r"^T-\d{4}-\d{4}$")
    bet_reference: str | None = Field(default=None, pattern=r"^B-\d{4}-\d{6}$")
    client_id: str | None = Field(default=None, pattern=r"^C-\d{6}$")

    @model_validator(mode="after")
    def _require_criterion(self) -> GetPaymentStatusArgs:
        if not (self.payment_id or self.ticket_id or self.bet_reference or self.client_id):
            raise ValueError("Au moins un critère de recherche de paiement est requis")
        return self


class ProposeRefundArgs(_StrictModel):
    client_id: str = Field(pattern=r"^C-\d{6}$")
    amount_cents: int = Field(ge=1, le=500_000_000)
    reason: str = Field(min_length=3, max_length=500)
    payment_id: str | None = Field(default=None, pattern=r"^P-\d{4}-\d{6}$")
    ticket_id: str | None = Field(default=None, pattern=r"^T-\d{4}-\d{4}$")


class ProposeGoodwillCreditArgs(_StrictModel):
    client_id: str = Field(pattern=r"^C-\d{6}$")
    amount_cents: int = Field(ge=1, le=5_000_000)
    reason: str = Field(min_length=3, max_length=500)
    ticket_id: str | None = Field(default=None, pattern=r"^T-\d{4}-\d{4}$")


class ProposeAccountUnblockArgs(_StrictModel):
    client_id: str = Field(pattern=r"^C-\d{6}$")
    reason: str = Field(min_length=3, max_length=500)
    ticket_id: str | None = Field(default=None, pattern=r"^T-\d{4}-\d{4}$")


class ActivateAutoExclusionArgs(_StrictModel):
    client_id: str = Field(pattern=r"^C-\d{6}$")
    duration: Literal["24h", "7d", "30d", "12m", "definitive"]
    reason: str | None = Field(default=None, max_length=500)
    ticket_id: str | None = Field(default=None, pattern=r"^T-\d{4}-\d{4}$")


@dataclass(frozen=True, slots=True)
class ToolContext:
    actor: AgentActor
    trace_id: str
    agent: str | None = None
    run_id: uuid.UUID | None = None
    approval_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ToolExecutionResult:
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    status: str = "ok"
    reused: bool = False
    tool_call_id: str | None = None


ToolHandler = Callable[[AsyncSession, BaseModel, ToolContext], Awaitable[dict[str, Any]]]
ToolPrecheck = Callable[[AsyncSession, BaseModel, ToolContext], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    args_model: type[BaseModel]
    mode: Literal["read", "write_direct", "write_sensitive"]
    required_scopes: frozenset[str]
    handler: ToolHandler
    precheck: ToolPrecheck | None = None

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _client_payload(client: Client) -> dict[str, Any]:
    return {
        "id": client.id,
        "full_name": f"{client.first_name} {client.last_name}",
        "birth_date": client.birth_date.isoformat(),
        "agency_id": client.agency_id,
        "kyc_level": client.kyc_level,
        "kyc_status": client.kyc_status,
        "account_status": client.account_status,
        "balance_cents": client.balance_cents,
        "iban_last4": client.iban_last4,
        "daily_stake_limit_cents": client.daily_stake_limit_cents,
        "auto_exclusion_until": _iso(client.auto_exclusion_until),
        "flags": client.flags,
    }


def _ticket_payload(ticket: Ticket) -> dict[str, Any]:
    return {
        "id": ticket.id,
        "client_id": ticket.client_id,
        "agency_id": ticket.agency_id,
        "channel": ticket.channel,
        "subject": ticket.subject,
        "body": ticket.body,
        "category": ticket.category,
        "priority": ticket.priority,
        "status": ticket.status,
        "assigned_agent": ticket.assigned_agent,
        "created_at": _iso(ticket.created_at),
        "updated_at": _iso(ticket.updated_at),
    }


def _payment_payload(payment: Payment) -> dict[str, Any]:
    return {
        "id": payment.id,
        "client_id": payment.client_id,
        "ticket_id": payment.ticket_id,
        "bet_reference": payment.bet_reference,
        "type": payment.type,
        "status": payment.status,
        "method": payment.method,
        "amount_cents": payment.amount_cents,
        "gross_cents": payment.gross_cents,
        "withholding_cents": payment.withholding_cents,
        "currency": payment.currency,
        "iban_last4": payment.iban_last4,
        "reference": payment.reference,
        "created_at": _iso(payment.created_at),
        "completed_at": _iso(payment.completed_at),
    }


def _ensure_client_access(client: Client | None, ctx: ToolContext) -> Client:
    if client is None:
        raise ToolBusinessRuleError("Client introuvable")
    if (
        ctx.actor.role in RESTRICTED_AGENCY_ROLES
        and client.agency_id != ctx.actor.agency_id
    ):
        raise ToolPermissionError("Client hors de l'agence de l'employé")
    return client


async def _load_client(
    session: AsyncSession, client_id: str, ctx: ToolContext
) -> Client:
    return _ensure_client_access(await session.get(Client, client_id), ctx)


async def _load_ticket(
    session: AsyncSession, ticket_id: str, ctx: ToolContext
) -> Ticket:
    row = (
        await session.execute(
            select(Ticket, Client)
            .join(Client, Client.id == Ticket.client_id)
            .where(Ticket.id == ticket_id)
        )
    ).first()
    if row is None:
        raise ToolBusinessRuleError("Ticket introuvable")
    ticket, client = row
    _ensure_client_access(client, ctx)
    return ticket


def _check_scope_and_profile(tool: ToolDefinition, ctx: ToolContext) -> None:
    if not tool.required_scopes.issubset(ctx.actor.scopes):
        raise ToolPermissionError(
            f"Scope OAuth2 insuffisant pour l'outil {tool.name}"
        )
    if ctx.agent:
        try:
            agent_name = AgentName(ctx.agent)
        except ValueError as exc:
            raise ToolPermissionError("Profil d'agent inconnu") from exc
        if tool.name not in AGENT_TOOL_PROFILES[agent_name]:
            raise ToolPermissionError(
                f"Outil {tool.name} hors du profil de {agent_name.value}"
            )


async def _search_client(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(SearchClientArgs, raw)
    query = select(Client)
    if args.client_id:
        query = query.where(Client.id == args.client_id)
    elif args.email:
        query = query.where(Client.email == args.email.lower())
    else:
        query = query.where(Client.last_name.ilike(f"%{args.last_name}%"))
    if ctx.actor.role in RESTRICTED_AGENCY_ROLES:
        query = query.where(Client.agency_id == ctx.actor.agency_id)
    result = await session.execute(query.order_by(Client.id).limit(5))
    clients = [_client_payload(client) for client in result.scalars()]
    return {"count": len(clients), "clients": clients}


async def _get_ticket(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(GetTicketArgs, raw)
    ticket = await _load_ticket(session, args.ticket_id, ctx)
    return {"ticket": _ticket_payload(ticket)}


async def _create_ticket(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(CreateTicketArgs, raw)
    await _load_client(session, args.client_id, ctx)
    sequence = await session.scalar(text("SELECT nextval('ticket_number_seq')"))
    year = utcnow().year
    now = utcnow()
    ticket = Ticket(
        id=f"T-{year}-{int(sequence or 1):04d}",
        client_id=args.client_id,
        agency_id=args.agency_id or ctx.actor.agency_id,
        channel="console",
        created_by_role=ctx.actor.role,
        subject=args.subject,
        body=args.body,
        category=args.category,
        priority=args.priority,
        status="nouveau",
        assigned_agent=args.assigned_agent,
        created_at=now,
        updated_at=now,
    )
    session.add(ticket)
    await session.flush()
    return {"ticket": _ticket_payload(ticket)}


async def _update_ticket(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(UpdateTicketArgs, raw)
    ticket = await _load_ticket(session, args.ticket_id, ctx)
    changes = args.model_dump(exclude_unset=True, exclude_none=True)
    changes.pop("ticket_id", None)
    for field_name, value in changes.items():
        setattr(ticket, field_name, value)
    ticket.updated_at = utcnow()
    await session.flush()
    return {"ticket": _ticket_payload(ticket), "updated_fields": sorted(changes)}


async def _get_payment_status(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(GetPaymentStatusArgs, raw)
    query = select(Payment)
    if args.payment_id:
        query = query.where(Payment.id == args.payment_id)
    elif args.ticket_id:
        query = query.where(Payment.ticket_id == args.ticket_id)
    elif args.bet_reference:
        query = query.where(Payment.bet_reference == args.bet_reference)
    elif args.client_id:
        await _load_client(session, args.client_id, ctx)
        query = query.where(Payment.client_id == args.client_id)
    else:
        raise ToolBusinessRuleError("Critère de paiement manquant")
    result = await session.execute(query.order_by(Payment.created_at.desc()).limit(8))
    payments = list(result.scalars())
    if payments and ctx.actor.role in RESTRICTED_AGENCY_ROLES:
        client_ids = {payment.client_id for payment in payments}
        clients = {
            client.id: client
            for client in (
                await session.execute(select(Client).where(Client.id.in_(client_ids)))
            ).scalars()
        }
        for client_id in client_ids:
            _ensure_client_access(clients.get(client_id), ctx)
    return {"count": len(payments), "payments": [_payment_payload(p) for p in payments]}


async def _precheck_refund(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> None:
    args = cast(ProposeRefundArgs, raw)
    await _load_client(session, args.client_id, ctx)
    if args.payment_id:
        payment = await session.get(Payment, args.payment_id)
        if payment is None or payment.client_id != args.client_id:
            raise ToolBusinessRuleError("Paiement introuvable pour ce client")
        if args.amount_cents > payment.amount_cents:
            raise ToolBusinessRuleError(
                "Le remboursement dépasse le montant de l'opération d'origine"
            )


async def _execute_refund(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(ProposeRefundArgs, raw)
    client = await _load_client(session, args.client_id, ctx)
    payment: Payment | None = None
    if args.payment_id:
        payment = await session.get(Payment, args.payment_id)
        if payment is None or payment.client_id != client.id:
            raise ToolBusinessRuleError("Paiement introuvable pour ce client")
    if payment is not None:
        payment.status = "completed"
        payment.completed_at = utcnow()
        metadata = dict(payment.metadata_json or {})
        metadata.update(
            {
                "approval_id": str(ctx.approval_id) if ctx.approval_id else None,
                "refund_reason": args.reason,
                "refund_amount_cents": args.amount_cents,
            }
        )
        payment.metadata_json = metadata
        await session.flush()
        return {
            "payment": _payment_payload(payment),
            "executed": True,
            "action": "propose_refund",
        }
    sequence = await session.scalar(text("SELECT nextval('payment_number_seq')"))
    now = utcnow()
    payment = Payment(
        id=f"P-{now.year}-{int(sequence or 1):06d}",
        client_id=client.id,
        ticket_id=args.ticket_id,
        bet_reference=None,
        type="refund",
        status="completed",
        method="bank_transfer",
        amount_cents=args.amount_cents,
        gross_cents=args.amount_cents,
        withholding_cents=0,
        currency="XAF",
        iban_last4=client.iban_last4,
        reference=f"Remboursement exceptionnel — {args.reason}"[:300],
        created_at=now,
        completed_at=now,
        metadata_json={
            "approval_id": str(ctx.approval_id) if ctx.approval_id else None,
            "reason": args.reason,
            "source_ticket_id": args.ticket_id,
        },
    )
    session.add(payment)
    await session.flush()
    return {
        "payment": _payment_payload(payment),
        "executed": True,
        "action": "propose_refund",
    }


async def _precheck_goodwill(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> None:
    args = cast(ProposeGoodwillCreditArgs, raw)
    client = await _load_client(session, args.client_id, ctx)
    if client.account_status == "auto_excluded":
        raise ToolBusinessRuleError(
            "Aucun geste commercial n'est autorisé pour un client auto-exclu"
        )


async def _execute_goodwill(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(ProposeGoodwillCreditArgs, raw)
    client = await _load_client(session, args.client_id, ctx)
    sequence = await session.scalar(text("SELECT nextval('payment_number_seq')"))
    now = utcnow()
    payment = Payment(
        id=f"P-{now.year}-{int(sequence or 1):06d}",
        client_id=client.id,
        ticket_id=args.ticket_id,
        bet_reference=None,
        type="refund",
        status="completed",
        method="bank_transfer",
        amount_cents=args.amount_cents,
        gross_cents=args.amount_cents,
        withholding_cents=0,
        currency="XAF",
        iban_last4=client.iban_last4,
        reference=f"Geste commercial — {args.reason}"[:300],
        created_at=now,
        completed_at=now,
        metadata_json={
            "approval_id": str(ctx.approval_id) if ctx.approval_id else None,
            "reason": args.reason,
            "kind": "goodwill_credit",
            "source_ticket_id": args.ticket_id,
        },
    )
    session.add(payment)
    await session.flush()
    return {
        "payment": _payment_payload(payment),
        "executed": True,
        "action": "propose_goodwill_credit",
    }


async def _precheck_unblock(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> None:
    args = cast(ProposeAccountUnblockArgs, raw)
    client = await _load_client(session, args.client_id, ctx)
    if client.account_status != "suspended":
        raise ToolBusinessRuleError("Le compte n'est pas suspendu")


async def _execute_unblock(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(ProposeAccountUnblockArgs, raw)
    client = await _load_client(session, args.client_id, ctx)
    if client.account_status != "suspended":
        raise ToolBusinessRuleError("Le compte n'est pas suspendu")
    client.account_status = "active"
    flags = dict(client.flags or {})
    flags["unblocked_by_approval"] = str(ctx.approval_id) if ctx.approval_id else None
    flags["unblock_reason"] = args.reason
    client.flags = flags
    await session.flush()
    return {
        "client": _client_payload(client),
        "executed": True,
        "action": "propose_account_unblock",
    }


async def _execute_auto_exclusion(
    session: AsyncSession, raw: BaseModel, ctx: ToolContext
) -> dict[str, Any]:
    args = cast(ActivateAutoExclusionArgs, raw)
    client = await _load_client(session, args.client_id, ctx)
    now = utcnow()
    if args.duration == "definitive":
        until = None
        flags_extra: dict[str, Any] = {"auto_exclusion_permanent": True}
    else:
        deltas: dict[str, timedelta] = {
            "24h": timedelta(hours=24),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "12m": timedelta(days=365),
        }
        until = now + deltas[args.duration]
        flags_extra = {"auto_exclusion_permanent": False}
    client.account_status = "auto_excluded"
    client.auto_exclusion_until = until
    flags = dict(client.flags or {})
    flags.update(
        {
            "auto_exclusion_duration": args.duration,
            "auto_exclusion_source": "conseiller",
            "auto_exclusion_started_at": now.isoformat(),
            "auto_exclusion_ticket_id": args.ticket_id,
            "auto_exclusion_reason": args.reason,
            **flags_extra,
        }
    )
    client.flags = flags
    await session.flush()
    return {
        "client": _client_payload(client),
        "executed": True,
        "action": "activate_auto_exclusion",
    }


def build_default_tools() -> dict[str, ToolDefinition]:
    agent_scope = frozenset({"agent"})
    return {
        "search_client": ToolDefinition(
            name="search_client",
            description=(
                "Rechercher un client du CRM de démonstration par identifiant, "
                "e-mail ou nom de famille."
            ),
            args_model=SearchClientArgs,
            mode="read",
            required_scopes=agent_scope,
            handler=_search_client,
        ),
        "get_ticket": ToolDefinition(
            name="get_ticket",
            description="Lire une demande/ticket du CRM de démonstration.",
            args_model=GetTicketArgs,
            mode="read",
            required_scopes=agent_scope,
            handler=_get_ticket,
        ),
        "create_ticket": ToolDefinition(
            name="create_ticket",
            description="Créer un ticket dans le CRM de démonstration.",
            args_model=CreateTicketArgs,
            mode="write_direct",
            required_scopes=agent_scope,
            handler=_create_ticket,
        ),
        "update_ticket": ToolDefinition(
            name="update_ticket",
            description="Mettre à jour un ticket du CRM de démonstration.",
            args_model=UpdateTicketArgs,
            mode="write_direct",
            required_scopes=agent_scope,
            handler=_update_ticket,
        ),
        "get_payment_status": ToolDefinition(
            name="get_payment_status",
            description=(
                "Consulter l'état d'un paiement ou les opérations d'un client "
                "dans l'ERP de démonstration."
            ),
            args_model=GetPaymentStatusArgs,
            mode="read",
            required_scopes=agent_scope,
            handler=_get_payment_status,
        ),
        "propose_refund": ToolDefinition(
            name="propose_refund",
            description=(
                "Proposer un remboursement exceptionnel. Action sensible : "
                "validation humaine obligatoire avant exécution."
            ),
            args_model=ProposeRefundArgs,
            mode="write_sensitive",
            required_scopes=agent_scope,
            handler=_execute_refund,
            precheck=_precheck_refund,
        ),
        "propose_goodwill_credit": ToolDefinition(
            name="propose_goodwill_credit",
            description=(
                "Proposer un geste commercial plafonné à 50 000 FCFA. Action sensible : "
                "validation humaine obligatoire avant exécution."
            ),
            args_model=ProposeGoodwillCreditArgs,
            mode="write_sensitive",
            required_scopes=agent_scope,
            handler=_execute_goodwill,
            precheck=_precheck_goodwill,
        ),
        "propose_account_unblock": ToolDefinition(
            name="propose_account_unblock",
            description=(
                "Proposer le déblocage d'un compte suspendu. Action sensible : "
                "validation humaine obligatoire avant exécution."
            ),
            args_model=ProposeAccountUnblockArgs,
            mode="write_sensitive",
            required_scopes=agent_scope,
            handler=_execute_unblock,
            precheck=_precheck_unblock,
        ),
        "activate_auto_exclusion": ToolDefinition(
            name="activate_auto_exclusion",
            description=(
                "Activer immédiatement une auto-exclusion protectrice demandée "
                "explicitement par le client."
            ),
            args_model=ActivateAutoExclusionArgs,
            mode="write_direct",
            required_scopes=agent_scope,
            handler=_execute_auto_exclusion,
        ),
    }


class ToolRegistry:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        redis: Redis | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._redis = redis
        self._tools = build_default_tools()

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> ToolDefinition:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(f"Outil inconnu : {name}")
        return tool

    def is_sensitive(self, name: str) -> bool:
        return name in SENSITIVE_TOOLS

    def openai_schemas(self, names: Sequence[str]) -> list[dict[str, Any]]:
        return [self.get(name).openai_schema() for name in names]

    def validate_arguments(self, name: str, raw_args: dict[str, Any]) -> BaseModel:
        tool = self.get(name)
        try:
            return tool.args_model.model_validate(raw_args)
        except Exception as exc:
            raise ToolValidationError(
                f"Arguments invalides pour {name}"
            ) from exc

    def authorize(self, name: str, ctx: ToolContext) -> ToolDefinition:
        tool = self.get(name)
        _check_scope_and_profile(tool, ctx)
        return tool

    async def precheck(
        self, name: str, raw_args: dict[str, Any], ctx: ToolContext
    ) -> BaseModel:
        tool = self.authorize(name, ctx)
        validated = self.validate_arguments(name, raw_args)
        if tool.precheck is not None:
            async with self._session_factory() as session:
                await tool.precheck(session, validated, ctx)
        return validated

    async def execute(
        self,
        name: str,
        raw_args: dict[str, Any],
        ctx: ToolContext,
        *,
        idempotency_key: str,
        approved_sensitive: bool = False,
    ) -> ToolExecutionResult:
        tool = self.get(name)
        try:
            validated = self.validate_arguments(name, raw_args)
            self.authorize(name, ctx)
        except ToolPermissionError as exc:
            await self._record_denied(tool, raw_args, ctx, idempotency_key, str(exc))
            raise
        except ToolValidationError as exc:
            await self._record_denied(tool, raw_args, ctx, idempotency_key, str(exc))
            raise

        if tool.mode == "write_sensitive" and not approved_sensitive:
            await self._record_denied(
                tool,
                raw_args,
                ctx,
                idempotency_key,
                "Validation humaine requise",
                status="pending_approval",
            )
            raise SensitiveApprovalRequiredError(
                "Une action sensible exige une validation humaine"
            )

        args_dict = validated.model_dump(mode="json", exclude_none=True)
        args_hash = hash_arguments(args_dict)
        cached = await self._redis_get(idempotency_key)
        if cached is not None:
            if cached.get("args_hash") != args_hash:
                raise ToolIdempotencyConflictError(
                    "Clé d'idempotence réutilisée avec d'autres arguments"
                )
            AGENT_TOOL_CALLS_TOTAL.labels(tool=tool.name, status="cached").inc()
            return ToolExecutionResult(
                tool_name=tool.name,
                arguments=args_dict,
                result=cast(dict[str, Any], cached.get("result") or {}),
                reused=True,
                tool_call_id=str(cached.get("tool_call_id"))
                if cached.get("tool_call_id")
                else None,
            )

        started = time.perf_counter()
        try:
            async with self._session_factory() as session:
                async with session.begin():
                    existing = await session.scalar(
                        select(ToolCall).where(
                            ToolCall.idempotency_key == idempotency_key
                        )
                    )
                    if existing is not None:
                        if existing.args_hash != args_hash:
                            raise ToolIdempotencyConflictError(
                                "Clé d'idempotence réutilisée avec d'autres arguments"
                            )
                        result = dict(existing.result_redacted or {})
                        AGENT_TOOL_CALLS_TOTAL.labels(
                            tool=tool.name, status="cached"
                        ).inc()
                        return ToolExecutionResult(
                            tool_name=tool.name,
                            arguments=args_dict,
                            result=result,
                            reused=True,
                            tool_call_id=str(existing.id),
                        )
                    result = await tool.handler(session, validated, ctx)
                    redacted_result = redact_mapping(result)
                    if not isinstance(redacted_result, dict):
                        redacted_result = {"value": redacted_result}
                    redacted_args = redact_mapping(args_dict)
                    if not isinstance(redacted_args, dict):
                        redacted_args = {"value": redacted_args}
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    tool_call = ToolCall(
                        id=uuid.uuid4(),
                        run_id=ctx.run_id,
                        approval_id=ctx.approval_id,
                        tool_name=tool.name,
                        mode=tool.mode,
                        args_redacted=redacted_args,
                        args_hash=args_hash,
                        result_redacted=redacted_result,
                        idempotency_key=idempotency_key,
                        status="ok",
                        latency_ms=latency_ms,
                    )
                    session.add(tool_call)
                    await session.flush()
                    await record_audit_event(
                        session,
                        actor=str(ctx.actor.id),
                        action=f"tool.{tool.name}",
                        subject_type="tool_call",
                        subject_id=str(tool_call.id),
                        payload={
                            "mode": tool.mode,
                            "idempotency_key": idempotency_key,
                            "args_hash": args_hash,
                            "args": args_dict,
                            "result": result,
                            "duration_ms": latency_ms,
                        },
                        trace_id=ctx.trace_id,
                    )
                    tool_call_id = str(tool_call.id)
        except IntegrityError:
            async with self._session_factory() as session:
                existing = await session.scalar(
                    select(ToolCall).where(ToolCall.idempotency_key == idempotency_key)
                )
            if existing is None:
                raise
            if existing.args_hash != args_hash:
                raise ToolIdempotencyConflictError(
                    "Clé d'idempotence réutilisée avec d'autres arguments"
                ) from None
            AGENT_TOOL_CALLS_TOTAL.labels(tool=tool.name, status="cached").inc()
            return ToolExecutionResult(
                tool_name=tool.name,
                arguments=args_dict,
                result=dict(existing.result_redacted or {}),
                reused=True,
                tool_call_id=str(existing.id),
            )
        except ToolError:
            raise
        except Exception as exc:
            logger.exception("agent_tool_failed", extra={"tool": tool.name})
            raise ToolBusinessRuleError("Erreur d'exécution de l'outil") from exc

        AGENT_TOOL_CALLS_TOTAL.labels(tool=tool.name, status="ok").inc()
        await self._redis_set(
            idempotency_key,
            {
                "args_hash": args_hash,
                "result": redacted_result,
                "tool_call_id": tool_call_id,
            },
        )
        return ToolExecutionResult(
            tool_name=tool.name,
            arguments=args_dict,
            result=result,
            tool_call_id=tool_call_id,
        )

    async def _record_denied(
        self,
        tool: ToolDefinition,
        raw_args: dict[str, Any],
        ctx: ToolContext,
        idempotency_key: str,
        reason: str,
        status: str = "denied",
    ) -> None:
        AGENT_TOOL_CALLS_TOTAL.labels(tool=tool.name, status=status).inc()
        try:
            async with self._session_factory() as session:
                async with session.begin():
                    existing = await session.scalar(
                        select(ToolCall).where(ToolCall.idempotency_key == idempotency_key)
                    )
                    if existing is None:
                        redacted_args = redact_mapping(raw_args)
                        if not isinstance(redacted_args, dict):
                            redacted_args = {"value": redacted_args}
                        tool_call = ToolCall(
                            id=uuid.uuid4(),
                            run_id=ctx.run_id,
                            approval_id=ctx.approval_id,
                            tool_name=tool.name,
                            mode=tool.mode,
                            args_redacted=redacted_args,
                            args_hash=hash_arguments(raw_args),
                            result_redacted={"error": reason},
                            idempotency_key=idempotency_key,
                            status=status,
                            latency_ms=0,
                        )
                        session.add(tool_call)
                        await session.flush()
                        await record_audit_event(
                            session,
                            actor=str(ctx.actor.id),
                            action="tool.denied",
                            subject_type="tool_call",
                            subject_id=str(tool_call.id),
                            payload={
                                "tool": tool.name,
                                "mode": tool.mode,
                                "reason": reason,
                                "args": raw_args,
                            },
                            trace_id=ctx.trace_id,
                        )
        except Exception:
            logger.warning(
                "agent_tool_denied_audit_failed",
                extra={"tool": tool.name},
            )

    async def _redis_get(self, key: str) -> dict[str, Any] | None:
        if self._redis is None:
            return None
        try:
            raw = await self._redis.get(f"guichet:idem:{key}")
            if raw:
                decoded = json.loads(str(raw))
                if isinstance(decoded, dict):
                    return cast(dict[str, Any], decoded)
        except Exception:
            logger.warning("agent_idempotency_redis_get_failed")
        return None

    async def _redis_set(self, key: str, payload: dict[str, Any]) -> None:
        if self._redis is None:
            return
        try:
            await self._redis.setex(
                f"guichet:idem:{key}",
                max(60, self._settings.idempotency_ttl_hours * 3600),
                json.dumps(payload, ensure_ascii=False, default=str),
            )
        except Exception:
            logger.warning("agent_idempotency_redis_set_failed")
