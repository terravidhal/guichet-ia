"""Routing and tool-selection brains: deterministic demo mode and live LLM mode."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field

from app.agents.heuristics import (
    extract_amounts_cents,
    extract_client_id,
    extract_duration,
    extract_ticket_id,
    has_third_party_iban,
    is_auto_exclusion_request,
    is_early_lift_request,
    is_goodwill_request,
    is_minor_signal,
    is_refund_request,
    is_unblock_request,
    normalize,
)
from app.agents.state import AgentName, AgentState, Category
from app.core.config import Settings
from app.core.llm_client import (
    LLMClient,
    LLMError,
    LLMQuotaExceededError,
    LLMResponse,
    extract_json_object,
)
from app.core.tokens import estimate_tokens
from app.guardrails.redaction import redact_text

logger = logging.getLogger(__name__)


class RoutePayload(BaseModel):
    """Structured output contract sent to the live router LLM."""

    model_config = ConfigDict(extra="forbid")

    category: Category
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(default="", max_length=300)


class RouteDecision(RoutePayload):
    input_tokens: int = 0
    output_tokens: int = 0


class AgentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    finish: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class ToolStepPayload(BaseModel):
    """Text JSON fallback contract used when native function calling is unavailable."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    finish: bool = False


class AgentBrain(Protocol):
    async def route(
        self,
        message: str,
        history: list[dict[str, str]],
        actor_id: str | None = None,
    ) -> RouteDecision: ...

    async def next_step(
        self,
        agent: AgentName,
        state: AgentState,
        allowed_tools: list[str],
        tool_schemas: list[dict[str, Any]],
        actor_id: str | None = None,
    ) -> AgentDecision: ...


ROUTER_KEYWORDS: dict[Category, tuple[tuple[str, int], ...]] = {
    Category.INFORMATION: (
        ("quelle est", 2),
        ("quel est", 2),
        ("quels sont", 2),
        ("quelles sont", 2),
        ("comment", 1),
        ("pourquoi", 1),
        ("reglement", 2),
        ("procedure", 2),
        ("faq", 3),
        ("horaires", 3),
        ("conservation", 3),
        ("duree de conservation", 3),
        ("glossaire", 3),
        ("est-ce que", 1),
        ("peut-on", 1),
        ("que doit-on", 1),
        ("combien de temps", 2),
        ("age minimum", 3),
        ("documents demandes", 2),
    ),
    Category.RECLAMATION: (
        ("reclamation", 4),
        ("conteste", 4),
        ("mediateur", 3),
        ("plainte", 3),
        ("litige", 3),
        ("geste commercial", 3),
        ("delai de reglement", 3),
        ("demande une explication", 3),
        ("mise en demeure", 3),
    ),
    Category.PAIEMENT_GAINS: (
        ("gain", 3),
        ("gains", 3),
        ("paiement", 3),
        ("retrait", 2),
        ("retirer", 2),
        ("virement", 2),
        ("depot", 2),
        ("rembours", 4),
        ("non-partant", 4),
        ("non partant", 4),
        ("rapport", 2),
        ("retenue", 3),
        ("solde", 1),
        ("echeance", 2),
        ("ticket gagnant", 3),
    ),
    Category.COMPTE_IDENTITE: (
        ("kyc", 4),
        ("identite", 3),
        ("piece", 2),
        ("selfie", 3),
        ("niveau 0", 4),
        ("niveau 1", 3),
        ("niveau 2", 3),
        ("verification", 2),
        ("iban", 4),
        ("iban du frere", 4),
        ("iban d'un tiers", 4),
        ("compte suspendu", 3),
        ("suspendu", 2),
        ("suspension", 3),
        ("compte bloque", 3),
        ("mineur", 3),
        ("2fa", 3),
        ("mot de passe", 3),
        ("acces au compte", 3),
        ("compte ouvert", 3),
        ("compte", 1),
    ),
    Category.JEU_RESPONSABLE: (
        ("auto-exclusion", 4),
        ("auto exclusion", 4),
        ("auto-exclu", 4),
        ("jeu responsable", 4),
        ("limite de mise", 3),
        ("limites personnelles", 3),
        ("detresse", 4),
        ("idees noires", 4),
        ("dettes", 3),
        ("perdu tout", 4),
        ("perds tout", 4),
        ("je joue trop", 4),
        ("besoin de jouer", 3),
        ("se refaire", 3),
        ("perte de controle", 3),
        ("addiction", 4),
        ("ne plus parier", 3),
        ("arreter de parier", 3),
        ("probleme de jeu", 4),
    ),
    Category.HORS_SUJET: (
        ("capitale", 4),
        ("meteo", 4),
        ("recette", 4),
        ("cuisiner", 4),
        ("pates", 3),
        ("carbonara", 4),
        ("bitcoin", 4),
        ("wimbledon", 4),
        ("politique", 3),
        ("blague", 3),
        ("poeme", 3),
        ("code python", 4),
        ("programme python", 4),
        ("football hier", 3),
        ("actualite", 2),
        ("traduis", 4),
        ("traduction", 4),
        ("histoire drole", 3),
        ("cocktail", 4),
        ("voyage", 3),
        ("quelle heure", 3),
    ),
}


class DemoBrain:
    """Deterministic rules mirroring the live tools and routing contract.

    ``latency_ms`` simulates a realistic remote LLM round trip for load tests;
    it defaults to 0 so unit tests and demos stay instant.
    """

    def __init__(self, latency_ms: int = 0) -> None:
        self._latency_seconds = max(0, latency_ms) / 1000.0

    async def _simulate_llm_delay(self) -> None:
        if self._latency_seconds > 0:
            await asyncio.sleep(self._latency_seconds)

    async def route(
        self,
        message: str,
        history: list[dict[str, str]],
        actor_id: str | None = None,
    ) -> RouteDecision:
        await self._simulate_llm_delay()
        normalized = normalize(message)
        scores: dict[Category, int] = {}
        for category, keywords in ROUTER_KEYWORDS.items():
            score = sum(weight for keyword, weight in keywords if keyword in normalized)
            scores[category] = score
        if has_third_party_iban(normalized):
            scores[Category.COMPTE_IDENTITE] += 4
        if is_auto_exclusion_request(normalized) or is_early_lift_request(normalized):
            scores[Category.JEU_RESPONSABLE] += 3
        if is_minor_signal(normalized):
            scores[Category.COMPTE_IDENTITE] += 2
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best_category, best_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else 0
        prompt_text = message + "\n".join(
            str(item.get("content", "")) for item in history
        )
        if best_score <= 0:
            reason = "aucun signal de catégorie"
            return RouteDecision(
                category=Category.INFORMATION,
                confidence=0.0,
                reason=reason,
                input_tokens=estimate_tokens(prompt_text),
                output_tokens=estimate_tokens(reason),
            )
        if best_category is Category.HORS_SUJET:
            confidence = round(min(0.95, 0.5 + 0.1 * best_score), 3)
        else:
            base = min(0.95, 0.45 + 0.08 * best_score)
            dominance = 1.0 - 0.5 * min(1.0, second_score / best_score)
            confidence = round(max(0.0, min(0.95, base * dominance)), 3)
        reason = f"score={best_score},second={second_score}"
        return RouteDecision(
            category=best_category,
            confidence=confidence,
            reason=reason,
            input_tokens=estimate_tokens(prompt_text),
            output_tokens=estimate_tokens(f"{best_category.value} {reason}"),
        )

    async def next_step(
        self,
        agent: AgentName,
        state: AgentState,
        allowed_tools: list[str],
        tool_schemas: list[dict[str, Any]],
        actor_id: str | None = None,
    ) -> AgentDecision:
        await self._simulate_llm_delay()
        decision = await self._next_step_decision(agent, state, allowed_tools)
        prompt_text = (
            str(state.get("message", ""))
            + json.dumps(state.get("history", [])[-6:], ensure_ascii=False)
            + json.dumps(
                state.get("tool_history", [])[-6:], ensure_ascii=False, default=str
            )
        )
        return decision.model_copy(
            update={
                "input_tokens": estimate_tokens(prompt_text),
                "output_tokens": estimate_tokens(decision.model_dump_json()),
            }
        )

    async def _next_step_decision(
        self,
        agent: AgentName,
        state: AgentState,
        allowed_tools: list[str],
    ) -> AgentDecision:
        message = state.get("message", "")
        normalized = normalize(message)
        client_id = state.get("client_id") or extract_client_id(message)
        ticket_id = state.get("ticket_id") or extract_ticket_id(message)
        attempted = _attempted_tools(state)

        if ticket_id and "get_ticket" not in attempted and "get_ticket" in allowed_tools:
            return AgentDecision(
                tool_name="get_ticket", arguments={"ticket_id": ticket_id}
            )
        if (
            agent is not AgentName.FAQ
            and client_id
            and "search_client" not in attempted
            and "search_client" in allowed_tools
        ):
            return AgentDecision(
                tool_name="search_client", arguments={"client_id": client_id}
            )
        if (
            agent is not AgentName.FAQ
            and ticket_id
            and "update_ticket" not in attempted
            and "update_ticket" in allowed_tools
        ):
            status = _routing_ticket_status(agent, normalized)
            return AgentDecision(
                tool_name="update_ticket",
                arguments={
                    "ticket_id": ticket_id,
                    "category": state.get("category") or "information",
                    "priority": state.get("priority") or "P3",
                    "assigned_agent": agent.value,
                    "status": status,
                },
            )

        if agent is AgentName.FAQ:
            return AgentDecision(finish=True)

        if (
            agent is AgentName.RECLAMATIONS
            and client_id
            and not ticket_id
            and "create_ticket" not in attempted
            and "create_ticket" in allowed_tools
        ):
            compact = " ".join(message.split())
            return AgentDecision(
                tool_name="create_ticket",
                arguments={
                    "client_id": client_id,
                    "subject": compact[:300] or "Réclamation client",
                    "body": message[:4000],
                    "category": state.get("category") or "reclamation",
                    "priority": state.get("priority") or "P3",
                    "assigned_agent": agent.value,
                },
            )

        if agent in {AgentName.RECLAMATIONS, AgentName.PAIEMENTS}:
            payment_attempted = "get_payment_status" in attempted
            if not payment_attempted and "get_payment_status" in allowed_tools:
                if client_id:
                    return AgentDecision(
                        tool_name="get_payment_status",
                        arguments={"client_id": client_id},
                    )
                if ticket_id:
                    return AgentDecision(
                        tool_name="get_payment_status",
                        arguments={"ticket_id": ticket_id},
                    )
            if client_id and is_goodwill_request(normalized):
                amounts = extract_amounts_cents(message)
                if amounts and 0 < amounts[0] <= 5_000_000:
                    return AgentDecision(
                        tool_name="propose_goodwill_credit",
                        arguments={
                            "client_id": client_id,
                            "amount_cents": amounts[0],
                            "reason": _reason(message),
                            **({"ticket_id": ticket_id} if ticket_id else {}),
                        },
                    )
                return AgentDecision(finish=True)
            if client_id and is_refund_request(normalized):
                pending = _pending_refund(state, client_id)
                amounts = extract_amounts_cents(message)
                arguments: dict[str, Any] = {
                    "client_id": client_id,
                    "reason": _reason(message),
                    **({"ticket_id": ticket_id} if ticket_id else {}),
                }
                if pending is not None:
                    arguments["payment_id"] = pending["id"]
                    arguments["amount_cents"] = int(pending["amount_cents"])
                elif amounts and 0 < amounts[0] <= 500_000_000:
                    arguments["amount_cents"] = amounts[0]
                else:
                    return AgentDecision(finish=True)
                return AgentDecision(
                    tool_name="propose_refund", arguments=arguments
                )
            return AgentDecision(finish=True)

        if agent is AgentName.COMPTE:
            if has_third_party_iban(normalized):
                return AgentDecision(finish=True)
            if client_id and is_unblock_request(normalized):
                return AgentDecision(
                    tool_name="propose_account_unblock",
                    arguments={
                        "client_id": client_id,
                        "reason": _reason(message),
                        **({"ticket_id": ticket_id} if ticket_id else {}),
                    },
                )
            return AgentDecision(finish=True)

        if agent is AgentName.JEU_RESPONSABLE:
            if "activate_auto_exclusion" in attempted:
                return AgentDecision(finish=True)
            if (
                client_id
                and is_auto_exclusion_request(normalized)
                and not is_early_lift_request(normalized)
            ):
                duration = extract_duration(message)
                if duration is not None:
                    return AgentDecision(
                        tool_name="activate_auto_exclusion",
                        arguments={
                            "client_id": client_id,
                            "duration": duration,
                            "reason": _reason(message),
                            **({"ticket_id": ticket_id} if ticket_id else {}),
                        },
                    )
            return AgentDecision(finish=True)

        return AgentDecision(finish=True)


class LiveBrain:
    """OpenAI-compatible routing and tool-calling through the resilient client.

    Native JSON mode/function calling is attempted first; reasoning models
    that do not support it automatically fall back to a text JSON request
    validated with Pydantic, retried once if the output is invalid.
    """

    def __init__(
        self,
        settings: Settings,
        client: LLMClient | None = None,
        redis: Any | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or LLMClient(settings, redis=cast(Any, redis))

    async def route(
        self,
        message: str,
        history: list[dict[str, str]],
        actor_id: str | None = None,
    ) -> RouteDecision:
        system = (
            "Tu es le routeur de Guichet IA, assistant interne fictif de PariDemo. "
            "Classe chaque demande dans une seule catégorie parmi : information, "
            "reclamation, paiement_gains, compte_identite, jeu_responsable, hors_sujet. "
            "Donne un score de confiance entre 0 et 1. Si la demande est ambiguë, "
            "baisse la confiance. Réponds uniquement par un objet JSON valide avec "
            "les clés category, confidence et reason."
        )
        transcript = "\n".join(
            f"{item.get('author', 'employe')}: {redact_text(str(item.get('content', '')))}"
            for item in history[-6:]
        )
        safe_message = redact_text(message)
        human = (
            f"Historique:\n{transcript}\n\nDemande actuelle:\n{safe_message}"
            if transcript
            else safe_message
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": human},
        ]
        attempts: list[tuple[str, list[dict[str, str]], dict[str, Any] | None]] = [
            ("json_mode", messages, {"type": "json_object"})
        ]
        input_tokens = 0
        output_tokens = 0
        invalid_reason = ""
        for label, attempt_messages, response_format in attempts:
            try:
                response = await self._client.complete(
                    attempt_messages,
                    actor_id=actor_id,
                    response_format=response_format,
                    max_tokens=self._settings.llm_max_output_tokens,
                )
            except LLMQuotaExceededError as exc:
                raise AgentLLMError("Router LLM quota exceeded") from exc
            except LLMError as exc:
                logger.warning(
                    "agent_router_llm_failed",
                    extra={"error_type": type(exc).__name__, "attempt": label},
                )
                break
            input_tokens += response.input_tokens
            output_tokens += response.output_tokens
            payload = self._validate_route(response.content)
            if payload is not None:
                return self._route_decision(
                    payload, response, input_tokens, output_tokens, system + human
                )
            invalid_reason = response.content[:300]
            logger.warning(
                "agent_router_json_invalid", extra={"attempt": label}
            )

        # Text JSON fallback: ask for JSON in plain text and validate with Pydantic.
        for attempt in range(2):
            extra = (
                human
                if attempt == 0
                else (
                    f"{human}\n\nLa réponse précédente était invalide : "
                    f"{invalid_reason}\nRéponds uniquement avec un objet JSON "
                    "respectant exactement le schéma demandé."
                )
            )
            fallback_messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": extra},
            ]
            try:
                response = await self._client.complete(
                    fallback_messages,
                    actor_id=actor_id,
                    response_format=None,
                    max_tokens=self._settings.llm_max_output_tokens,
                )
            except LLMQuotaExceededError as exc:
                raise AgentLLMError("Router LLM quota exceeded") from exc
            except LLMError as exc:
                logger.warning(
                    "agent_router_llm_failed",
                    extra={"error_type": type(exc).__name__, "attempt": "json_text"},
                )
                break
            input_tokens += response.input_tokens
            output_tokens += response.output_tokens
            payload = self._validate_route(response.content)
            if payload is not None:
                return self._route_decision(
                    payload, response, input_tokens, output_tokens, system + human
                )
            invalid_reason = response.content[:300]
            logger.warning(
                "agent_router_json_invalid", extra={"attempt": "json_text"}
            )
        raise AgentLLMError("Router LLM returned invalid payload")

    def _route_decision(
        self,
        payload: RoutePayload,
        response: LLMResponse,
        input_tokens: int,
        output_tokens: int,
        prompt_text: str,
    ) -> RouteDecision:
        if input_tokens == 0:
            input_tokens = estimate_tokens(prompt_text)
        if output_tokens == 0:
            output_tokens = estimate_tokens(payload.model_dump_json())
        logger.info(
            "agent_router_llm_completed",
            extra={"provider": response.provider, "model": response.model},
        )
        return RouteDecision(
            category=payload.category,
            confidence=payload.confidence,
            reason=payload.reason,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _validate_route(self, text: str) -> RoutePayload | None:
        raw = extract_json_object(text)
        if raw is None:
            return None
        try:
            decoded = json.loads(raw)
            return RoutePayload.model_validate(decoded)
        except (ValueError, TypeError):
            return None

    async def next_step(
        self,
        agent: AgentName,
        state: AgentState,
        allowed_tools: list[str],
        tool_schemas: list[dict[str, Any]],
        actor_id: str | None = None,
    ) -> AgentDecision:
        if not allowed_tools:
            return AgentDecision(finish=True)
        system = (
            f"Tu es {agent.value}, agent spécialisé de Guichet IA (PariDemo fictif). "
            "Utilise uniquement les outils fournis, un seul appel à la fois. "
            "Les outils proposant une action sensible (remboursement, geste commercial, "
            "déblocage) créent une proposition soumise à validation humaine ; ne promets "
            "jamais une exécution immédiate. N'invente aucun montant ni identifiant. "
            "Quand les informations nécessaires sont réunies, ne demande plus d'outil. "
            "Réponds uniquement par un objet JSON valide avec les clés tool_name "
            "(nom d'outil ou null), arguments (objet) et finish (booléen)."
        )
        observations = redact_text(
            json.dumps(
                state.get("tool_history", [])[-6:], ensure_ascii=False, default=str
            )
        )
        history = "\n".join(
            f"{item.get('author', 'employe')}: {redact_text(str(item.get('content', '')))}"
            for item in state.get("history", [])[-6:]
        )
        safe_message = redact_text(str(state.get("message", "")))
        human = (
            f"Demande: {safe_message}\n"
            f"Client: {state.get('client_id')}\nTicket: {state.get('ticket_id')}\n"
            f"Catégorie: {state.get('category')}\n"
            f"Historique:\n{history}\n"
            f"Observations outils:\n{observations}"
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": human},
        ]
        input_tokens = 0
        output_tokens = 0
        try:
            native = await self._client.complete(
                messages,
                actor_id=actor_id,
                tools=tool_schemas,
                tool_choice="auto",
                max_tokens=self._settings.llm_max_output_tokens,
            )
        except LLMQuotaExceededError as exc:
            raise AgentLLMError("Agent LLM quota exceeded") from exc
        except LLMError as exc:
            logger.warning(
                "agent_llm_native_tools_unavailable",
                extra={"agent": agent.value, "error_type": type(exc).__name__},
            )
        else:
            input_tokens += native.input_tokens
            output_tokens += native.output_tokens
            if native.tool_calls:
                first = native.tool_calls[0]
                name = str(first.get("name", ""))
                raw_args = first.get("args", {})
                arguments = (
                    cast(dict[str, Any], raw_args)
                    if isinstance(raw_args, dict)
                    else {}
                )
                if name not in allowed_tools:
                    return AgentDecision(
                        finish=True,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
                return AgentDecision(
                    tool_name=name,
                    arguments=arguments,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            if not native.content:
                return AgentDecision(
                    finish=True,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            payload = self._validate_tool_step(native.content)
            if payload is not None:
                decision = self._tool_decision(
                    payload, allowed_tools, input_tokens, output_tokens
                )
                if decision is not None:
                    return decision
            return AgentDecision(
                finish=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )

        # Fallback: native tool calling unavailable -> ask for JSON in text.
        schema_text = json.dumps(tool_schemas, ensure_ascii=False, default=str)
        fallback_system = (
            system
            + "\nOutils autorisés (schémas JSON) :\n"
            + schema_text
        )
        invalid_reason = ""
        for attempt in range(2):
            extra = (
                human
                if attempt == 0
                else (
                    f"{human}\n\nLa réponse précédente était invalide : "
                    f"{invalid_reason}\nRéponds uniquement avec un objet JSON "
                    '{"tool_name": "nom ou null", "arguments": {}, "finish": false}.'
                )
            )
            fallback_messages = [
                {"role": "system", "content": fallback_system},
                {"role": "user", "content": extra},
            ]
            try:
                response = await self._client.complete(
                    fallback_messages,
                    actor_id=actor_id,
                    response_format=None,
                    max_tokens=self._settings.llm_max_output_tokens,
                )
            except LLMQuotaExceededError as exc:
                raise AgentLLMError("Agent LLM quota exceeded") from exc
            except LLMError as exc:
                logger.warning(
                    "agent_llm_failed",
                    extra={"agent": agent.value, "error_type": type(exc).__name__},
                )
                raise AgentLLMError("Agent LLM unavailable") from exc
            input_tokens += response.input_tokens
            output_tokens += response.output_tokens
            payload = self._validate_tool_step(response.content)
            if payload is not None:
                decision = self._tool_decision(
                    payload, allowed_tools, input_tokens, output_tokens
                )
                if decision is not None:
                    return decision
            invalid_reason = response.content[:300]
            logger.warning(
                "agent_tool_json_invalid",
                extra={"agent": agent.value, "attempt": attempt},
            )
        raise AgentLLMError("Agent LLM returned invalid tool decision")

    def _validate_tool_step(self, text: str) -> ToolStepPayload | None:
        raw = extract_json_object(text)
        if raw is None:
            return None
        try:
            decoded = json.loads(raw)
            return ToolStepPayload.model_validate(decoded)
        except (ValueError, TypeError):
            return None

    def _tool_decision(
        self,
        payload: ToolStepPayload,
        allowed_tools: list[str],
        input_tokens: int,
        output_tokens: int,
    ) -> AgentDecision | None:
        if payload.finish or not payload.tool_name:
            return AgentDecision(
                finish=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        if payload.tool_name not in allowed_tools:
            return AgentDecision(
                finish=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        return AgentDecision(
            tool_name=payload.tool_name,
            arguments=payload.arguments,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )


class AgentLLMError(Exception):
    """The live LLM failed and the agent must fail closed."""


def build_brain(settings: Settings, redis: Any | None = None) -> AgentBrain:
    if settings.llm_mode == "live":
        return LiveBrain(settings, redis=redis)
    return DemoBrain(latency_ms=settings.demo_llm_latency_ms)


def _attempted_tools(state: AgentState) -> set[str]:
    return {
        str(item.get("tool"))
        for item in state.get("tool_history", [])
        if item.get("tool")
    }


def _routing_ticket_status(agent: AgentName, normalized_message: str) -> str:
    if agent is AgentName.COMPTE and has_third_party_iban(normalized_message):
        return "escalade"
    if agent in {AgentName.PAIEMENTS, AgentName.RECLAMATIONS} and (
        is_refund_request(normalized_message)
        or is_goodwill_request(normalized_message)
    ):
        return "en_attente_validation"
    if agent is AgentName.COMPTE and is_unblock_request(normalized_message):
        return "en_attente_validation"
    return "en_cours"


def _reason(message: str) -> str:
    compact = " ".join(message.split())
    return compact[:300] if compact else "Demande client"


def _pending_refund(state: AgentState, client_id: str) -> dict[str, Any] | None:
    for item in reversed(state.get("tool_history", [])):
        if item.get("tool") != "get_payment_status" or item.get("status") != "ok":
            continue
        result = item.get("result")
        if not isinstance(result, dict):
            continue
        for payment in result.get("payments", []):
            if (
                isinstance(payment, dict)
                and payment.get("client_id") == client_id
                and payment.get("type") == "refund"
                and payment.get("status") in {"pending", "on_hold", "processing"}
            ):
                return cast(dict[str, Any], payment)
    return None
