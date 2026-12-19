"""Conversation endpoint: /chat drives the multi-agent LangGraph."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, HTTPException, Request, status

from app.agents.schemas import ChatRequest, ChatResponse
from app.agents.service import AgentService, ConversationNotFoundError
from app.agents.state import AgentActor
from app.api.deps import AuthenticatedEmployee, CurrentEmployee
from app.core.security import Scope

router = APIRouter(tags=["agents"])


def actor_from_employee(employee: AuthenticatedEmployee) -> AgentActor:
    return AgentActor(
        id=employee.id,
        email=employee.email,
        role=employee.role,
        agency_id=employee.agency_id,
        scopes=frozenset(scope.value for scope in employee.scopes),
    )


def require_superviseur_scope(employee: AuthenticatedEmployee) -> None:
    if Scope.SUPERVISEUR not in employee.scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Le scope OAuth2 superviseur est requis.",
        )


@router.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    employee: CurrentEmployee,
) -> ChatResponse:
    service = cast(AgentService, request.app.state.agent_service)
    try:
        return await service.chat(actor_from_employee(employee), payload)
    except ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation introuvable.",
        ) from exc
