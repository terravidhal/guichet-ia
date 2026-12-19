"""Approval endpoints for human-in-the-loop validation (4 eyes)."""

from __future__ import annotations

import uuid
from typing import Literal, cast

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.agents.approvals import (
    ApprovalConflictError,
    ApprovalExpiredError,
    ApprovalForbiddenError,
    ApprovalNotFoundError,
    ApprovalService,
)
from app.agents.schemas import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalListResponse,
    ApprovalView,
)
from app.agents.service import AgentService, AgentServiceError
from app.api.deps import CurrentEmployee
from app.api.routes.chat import actor_from_employee, require_superviseur_scope

router = APIRouter(tags=["approvals"])

ApprovalStatus = Literal[
    "pending", "approved", "rejected", "expired", "invalidated"
]


@router.get("/approvals", response_model=ApprovalListResponse)
async def list_approvals(
    request: Request,
    employee: CurrentEmployee,
    status_filter: ApprovalStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
) -> ApprovalListResponse:
    require_superviseur_scope(employee)
    service = cast(ApprovalService, request.app.state.approvals)
    rows = await service.list(status=status_filter, limit=limit)
    items = [ApprovalView.from_model(row) for row in rows]
    return ApprovalListResponse(items=items, count=len(items))


@router.get("/approvals/{approval_id}", response_model=ApprovalView)
async def get_approval(
    approval_id: uuid.UUID,
    request: Request,
    employee: CurrentEmployee,
) -> ApprovalView:
    require_superviseur_scope(employee)
    service = cast(ApprovalService, request.app.state.approvals)
    try:
        approval = await service.get(approval_id)
    except ApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demande d'approbation introuvable.",
        ) from exc
    return ApprovalView.from_model(approval)


@router.post(
    "/approvals/{approval_id}/decision",
    response_model=ApprovalDecisionResponse,
)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    request: Request,
    employee: CurrentEmployee,
) -> ApprovalDecisionResponse:
    require_superviseur_scope(employee)
    service = cast(AgentService, request.app.state.agent_service)
    try:
        return await service.decide(
            actor_from_employee(employee),
            approval_id,
            payload.decision,
            payload.reason,
        )
    except ApprovalNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demande d'approbation introuvable.",
        ) from exc
    except ApprovalForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except (ApprovalExpiredError, ApprovalConflictError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except AgentServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
