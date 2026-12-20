"""Lazy persistence of the run/conversation rows before a first DB write.

Most requests never touch a write tool. Their conversation and run rows are
created in the single final transaction, which removes one WAL commit per
chat. Paths that write (tools, approvals) call ``ensure_run_started`` first so
foreign keys remain valid.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.state import AgentState
from app.db.models import AgentRun, Conversation, utcnow


async def ensure_run_started(
    session_factory: async_sessionmaker[AsyncSession],
    deps_state: AgentState,
    *,
    llm_mode: str,
) -> None:
    run_id = uuid.UUID(str(deps_state["run_id"]))
    conversation_id = uuid.UUID(str(deps_state["conversation_id"]))
    employee_id = uuid.UUID(str(deps_state["employee_id"]))
    trace_id = str(deps_state["trace_id"])
    message = str(deps_state.get("message", ""))
    now = utcnow()
    async with session_factory() as session:
        async with session.begin():
            if await session.get(AgentRun, run_id) is not None:
                return
            if await session.get(Conversation, conversation_id) is None:
                session.add(
                    Conversation(
                        id=conversation_id,
                        ticket_id=deps_state.get("ticket_id"),
                        client_id=deps_state.get("client_id"),
                        employee_id=employee_id,
                        channel="console",
                        status="open",
                        created_at=now,
                        updated_at=now,
                    )
                )
                await session.flush()
            session.add(
                AgentRun(
                    id=run_id,
                    conversation_id=conversation_id,
                    employee_id=employee_id,
                    trace_id=trace_id,
                    status="running",
                    llm_mode=llm_mode,
                    request_message_redacted=message[:4000],
                    created_at=now,
                    updated_at=now,
                )
            )

