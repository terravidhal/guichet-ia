"""Stateless chat orchestration and approval resume around the LangGraph graph."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, cast

from langgraph.types import Command
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.approvals import ApprovalOutcome, ApprovalService
from app.agents.schemas import (
    ApprovalDecisionResponse,
    ApprovalView,
    ChatRequest,
    ChatResponse,
    ToolHistoryView,
)
from app.agents.state import AgentActor, AgentState
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.logging import get_trace_id
from app.db.models import (
    AgentRun,
    ApprovalRequest,
    Conversation,
    ConversationMessage,
    utcnow,
)
from app.guardrails.output import FAIL_CLOSED_ANSWER
from app.guardrails.redaction import redact_text
from app.rag.schemas import SourceView

logger = logging.getLogger(__name__)


class ConversationNotFoundError(Exception):
    pass


class AgentServiceError(Exception):
    pass


def _sources_from_state(state: AgentState) -> list[SourceView]:
    sources: list[SourceView] = []
    for raw in state.get("sources", []):
        if isinstance(raw, dict):
            sources.append(SourceView.model_validate(raw))
    return sources


def _actions_from_state(state: AgentState) -> list[ToolHistoryView]:
    actions: list[ToolHistoryView] = []
    for item in cast(list[Any], state.get("tool_history", [])):
        if not isinstance(item, dict):
            continue
        result = item.get("result")
        actions.append(
            ToolHistoryView(
                tool=str(item.get("tool", "unknown")),
                status=str(item.get("status", "ok")),
                arguments=cast(dict[str, Any], item.get("arguments") or {}),
                result=cast(dict[str, Any], result)
                if isinstance(result, dict)
                else None,
            )
        )
    proposal = state.get("proposed_action")
    if (
        isinstance(proposal, dict)
        and state.get("final_status") == "waiting_approval"
        and proposal.get("tool")
    ):
        actions.append(
            ToolHistoryView(
                tool=str(proposal["tool"]),
                status="pending_approval",
                arguments=cast(dict[str, Any], proposal.get("arguments") or {}),
                result=None,
            )
        )
    return actions


class AgentService:
    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        graph: Any,
        approvals: ApprovalService,
        redis: Redis | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._graph = graph
        self._approvals = approvals
        self._redis = redis

    async def chat(self, actor: AgentActor, payload: ChatRequest) -> ChatResponse:
        trace_id = get_trace_id() or uuid.uuid4().hex
        run_id = uuid.uuid4()
        now = utcnow()
        redacted_message = redact_text(payload.message)
        history: list[dict[str, str]] = []

        async with self._session_factory() as session:
            async with session.begin():
                if payload.conversation_id is not None:
                    conversation = await session.get(
                        Conversation, payload.conversation_id
                    )
                    if conversation is None or conversation.employee_id != actor.id:
                        raise ConversationNotFoundError("Conversation introuvable")
                    history_rows = await session.execute(
                        select(ConversationMessage)
                        .where(
                            ConversationMessage.conversation_id == conversation.id
                        )
                        .order_by(ConversationMessage.created_at.desc())
                        .limit(self._settings.agent_history_limit)
                    )
                    history = [
                        {
                            "author": message.author_type,
                            "content": message.content_redacted,
                        }
                        for message in reversed(list(history_rows.scalars()))
                    ]
                else:
                    conversation = Conversation(
                        id=uuid.uuid4(),
                        ticket_id=payload.ticket_id,
                        client_id=payload.client_id,
                        employee_id=actor.id,
                        channel="console",
                        status="open",
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(conversation)
                    await session.flush()
                conversation_id = conversation.id
                conversation.status = "open"
                conversation.updated_at = now
                session.add(
                    ConversationMessage(
                        id=uuid.uuid4(),
                        conversation_id=conversation_id,
                        author_type="employee",
                        author_name=actor.email,
                        content_redacted=redacted_message,
                        trace_id=trace_id,
                        created_at=now,
                    )
                )
                session.add(
                    AgentRun(
                        id=run_id,
                        conversation_id=conversation_id,
                        employee_id=actor.id,
                        trace_id=trace_id,
                        status="running",
                        llm_mode=self._settings.llm_mode,
                        request_message_redacted=redacted_message,
                        created_at=now,
                        updated_at=now,
                    )
                )

        initial_state: AgentState = {
            "run_id": str(run_id),
            "conversation_id": str(conversation_id),
            "trace_id": trace_id,
            "employee_id": str(actor.id),
            "employee_email": actor.email,
            "employee_role": actor.role,
            "employee_agency_id": actor.agency_id,
            "scopes": sorted(actor.scopes),
            "message": payload.message,
            "history": history,
            "ticket_id": payload.ticket_id,
            "client_id": payload.client_id,
        }
        config = {"configurable": {"thread_id": str(run_id)}}
        started = time.perf_counter()
        try:
            result = cast(
                AgentState,
                await asyncio.wait_for(
                    self._graph.ainvoke(initial_state, config),
                    timeout=self._settings.agent_request_timeout_seconds,
                ),
            )
        except Exception as exc:
            logger.error(
                "agent_graph_failed",
                extra={"run_id": str(run_id), "error_type": type(exc).__name__},
            )
            await self._finalize_failure(
                run_id=run_id,
                conversation_id=conversation_id,
                status="escalated",
                answer=FAIL_CLOSED_ANSWER,
                latency_ms=int((time.perf_counter() - started) * 1000),
                trace_id=trace_id,
            )
            return ChatResponse(
                conversation_id=conversation_id,
                run_id=run_id,
                trace_id=trace_id,
                status="escalated",
                answer=FAIL_CLOSED_ANSWER,
                citations=[],
                sources=[],
                category=None,
                confidence=None,
                agent=None,
                priority=None,
                injection_detected=False,
                approval=None,
                actions=[],
                llm_mode=self._settings.llm_mode,
            )

        pending_interrupts = cast(Any, result).get("__interrupt__")
        interrupts: list[Any] = (
            list(pending_interrupts) if pending_interrupts else []
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        approval_view: ApprovalView | None = None
        final_status = str(result.get("final_status") or "completed")
        answer = str(result.get("answer") or "")
        if interrupts:
            interrupt_value = interrupts[0].value
            approval_id = uuid.UUID(str(interrupt_value["approval_id"]))
            approval = await self._approvals.get(approval_id)
            approval_view = ApprovalView.from_model(approval)
            final_status = "waiting_approval"
            answer = str(
                result.get("draft_answer")
                or f"Action sensible proposée ({approval.action}) en attente de "
                "validation humaine."
            )
            result = cast(
                AgentState, {**result, "final_status": final_status, "answer": answer}
            )
        elif result.get("approval_id"):
            approval = await self._approvals.get(uuid.UUID(str(result["approval_id"])))
            approval_view = ApprovalView.from_model(approval)

        await self._persist_run_outcome(
            run_id=run_id,
            conversation_id=conversation_id,
            state=result,
            status=final_status,
            answer=answer,
            latency_ms=latency_ms,
            trace_id=trace_id,
            append_message=True,
        )
        return ChatResponse(
            conversation_id=conversation_id,
            run_id=run_id,
            trace_id=trace_id,
            status=cast(Any, final_status),
            answer=answer,
            citations=list(result.get("citations", [])),
            sources=_sources_from_state(result),
            category=result.get("category"),
            confidence=result.get("confidence"),
            agent=result.get("assigned_agent"),
            priority=result.get("priority"),
            injection_detected=bool(result.get("injection_detected")),
            approval=approval_view,
            actions=_actions_from_state(result),
            llm_mode=self._settings.llm_mode,
        )

    async def decide(
        self,
        approver: AgentActor,
        approval_id: uuid.UUID,
        decision: str,
        reason: str | None,
    ) -> ApprovalDecisionResponse:
        trace_id = get_trace_id() or uuid.uuid4().hex
        outcome: ApprovalOutcome = await self._approvals.decide(
            approval_id,
            approver=approver,
            decision=cast(Any, decision),
            reason=reason,
            trace_id=trace_id,
        )
        approval = outcome.approval
        if not outcome.final:
            return ApprovalDecisionResponse(
                approval=ApprovalView.from_model(approval),
                final=False,
                already_decided=False,
                chat=None,
            )
        if approval.run_id is None:
            return ApprovalDecisionResponse(
                approval=ApprovalView.from_model(approval),
                final=True,
                already_decided=outcome.already_decided,
                chat=None,
            )
        run = await self._get_run(approval.run_id)
        if outcome.already_decided and (
            run is None or run.status != "waiting_approval"
        ):
            return ApprovalDecisionResponse(
                approval=ApprovalView.from_model(approval),
                final=True,
                already_decided=True,
                chat=None,
            )
        lock_key = f"guichet:approval:resume:{approval.id}"
        acquired = await self._acquire_lock(lock_key)
        if not acquired:
            return ApprovalDecisionResponse(
                approval=ApprovalView.from_model(approval),
                final=True,
                already_decided=outcome.already_decided,
                chat=None,
            )
        try:
            chat = await self._resume_after_decision(
                approval=approval,
                decision=decision,
                approver=approver,
                trace_id=trace_id,
            )
        finally:
            await self._release_lock(lock_key)
        refreshed = await self._approvals.get(approval_id)
        return ApprovalDecisionResponse(
            approval=ApprovalView.from_model(refreshed),
            final=True,
            already_decided=outcome.already_decided,
            chat=chat,
        )

    async def _resume_after_decision(
        self,
        *,
        approval: ApprovalRequest,
        decision: str,
        approver: AgentActor,
        trace_id: str,
    ) -> ChatResponse:
        assert approval.run_id is not None
        run_id = approval.run_id
        run = await self._get_run(run_id)
        config = {"configurable": {"thread_id": str(run_id)}}
        started = time.perf_counter()
        try:
            result = cast(
                AgentState,
                await asyncio.wait_for(
                    self._graph.ainvoke(
                        Command(
                            resume={
                                "approval_id": str(approval.id),
                                "decision": decision,
                                "decided_by": str(approver.id),
                            }
                        ),
                        config,
                    ),
                    timeout=self._settings.agent_request_timeout_seconds,
                ),
            )
        except Exception as exc:
            logger.error(
                "agent_resume_failed",
                extra={
                    "run_id": str(run_id),
                    "approval_id": str(approval.id),
                    "error_type": type(exc).__name__,
                },
            )
            raise AgentServiceError(
                "La reprise du graphe après validation a échoué"
            ) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        final_status = str(result.get("final_status") or "completed")
        answer = str(result.get("answer") or "")
        conversation_id = (
            run.conversation_id
            if run is not None and run.conversation_id is not None
            else uuid.UUID(str(result.get("conversation_id")))
        )
        await self._persist_run_outcome(
            run_id=run_id,
            conversation_id=conversation_id,
            state=result,
            status=final_status,
            answer=answer,
            latency_ms=latency_ms,
            trace_id=trace_id,
            append_message=True,
        )
        refreshed = await self._approvals.get(approval.id)
        return ChatResponse(
            conversation_id=conversation_id,
            run_id=run_id,
            trace_id=trace_id,
            status=cast(Any, final_status),
            answer=answer,
            citations=list(result.get("citations", [])),
            sources=_sources_from_state(result),
            category=result.get("category"),
            confidence=result.get("confidence"),
            agent=result.get("assigned_agent"),
            priority=result.get("priority"),
            injection_detected=bool(result.get("injection_detected")),
            approval=ApprovalView.from_model(refreshed),
            actions=_actions_from_state(result),
            llm_mode=self._settings.llm_mode,
        )

    async def _acquire_lock(self, key: str) -> bool:
        if self._redis is None:
            return True
        try:
            return bool(
                await self._redis.set(key, "1", nx=True, ex=60)
            )
        except Exception:
            logger.warning("agent_resume_lock_unavailable")
            return True

    async def _release_lock(self, key: str) -> None:
        if self._redis is None:
            return
        try:
            await self._redis.delete(key)
        except Exception:
            logger.warning("agent_resume_lock_release_failed")

    async def _get_run(self, run_id: uuid.UUID) -> AgentRun | None:
        async with self._session_factory() as session:
            return await session.get(AgentRun, run_id)

    async def _persist_run_outcome(
        self,
        *,
        run_id: uuid.UUID,
        conversation_id: uuid.UUID,
        state: AgentState,
        status: str,
        answer: str,
        latency_ms: int,
        trace_id: str,
        append_message: bool,
    ) -> None:
        now = utcnow()
        input_tokens = int(state.get("input_tokens", 0))
        output_tokens = int(state.get("output_tokens", 0))
        async with self._session_factory() as session:
            async with session.begin():
                run = await session.get(AgentRun, run_id)
                actor_id = str(state.get("employee_id") or "system")
                if run is not None:
                    run.status = status
                    run.category = state.get("category")
                    run.confidence = state.get("confidence")
                    run.assigned_agent = state.get("assigned_agent")
                    run.priority = state.get("priority")
                    run.injection_detected = bool(state.get("injection_detected"))
                    run.answer_redacted = redact_text(answer)[:8000]
                    run.latency_ms = latency_ms
                    run.input_tokens = input_tokens
                    run.output_tokens = output_tokens
                    run.updated_at = now
                    if run.employee_id is not None:
                        actor_id = str(run.employee_id)
                await record_audit_event(
                    session,
                    actor=actor_id,
                    action="agent.response",
                    subject_type="agent_run",
                    subject_id=str(run_id),
                    payload={
                        "status": status,
                        "latency_ms": latency_ms,
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "llm_mode": self._settings.llm_mode,
                        "category": state.get("category"),
                        "assigned_agent": state.get("assigned_agent"),
                        "citations": list(state.get("citations", [])),
                        "injection_detected": bool(
                            state.get("injection_detected")
                        ),
                        "error": state.get("error"),
                        "answer": redact_text(answer)[:1000],
                    },
                    trace_id=trace_id,
                )
                conversation = await session.get(Conversation, conversation_id)
                if conversation is not None:
                    conversation.status = (
                        "waiting_approval"
                        if status == "waiting_approval"
                        else "open"
                    )
                    conversation.updated_at = now
                if append_message:
                    session.add(
                        ConversationMessage(
                            id=uuid.uuid4(),
                            conversation_id=conversation_id,
                            author_type="agent_ia",
                            author_name="Guichet IA",
                            content_redacted=redact_text(answer)[:8000],
                            trace_id=trace_id,
                            created_at=now,
                        )
                    )

    async def _finalize_failure(
        self,
        *,
        run_id: uuid.UUID,
        conversation_id: uuid.UUID,
        status: str,
        answer: str,
        latency_ms: int,
        trace_id: str,
    ) -> None:
        try:
            await self._persist_run_outcome(
                run_id=run_id,
                conversation_id=conversation_id,
                state={},
                status=status,
                answer=answer,
                latency_ms=latency_ms,
                trace_id=trace_id,
                append_message=True,
            )
        except Exception:
            logger.exception("agent_failure_persist_failed")
