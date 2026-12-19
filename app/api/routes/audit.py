"""Audit journal endpoint restricted to supervisor and admin scopes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedEmployee, CurrentEmployee
from app.audit.service import list_audit_events
from app.core.security import Scope
from app.db.session import get_session

router = APIRouter(tags=["audit"])


class AuditEventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    trace_id: str
    actor: str
    action: str
    subject_type: str
    subject_id: str
    payload_redacted: dict[str, Any]
    prev_hash: str
    event_hash: str


class AuditListResponse(BaseModel):
    items: list[AuditEventView]
    count: int
    limit: int
    offset: int


def require_audit_scope(employee: AuthenticatedEmployee) -> None:
    if (
        Scope.SUPERVISEUR not in employee.scopes
        and Scope.ADMIN not in employee.scopes
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Les scopes superviseur ou admin sont requis pour consulter l'audit.",
        )


@router.get("/audit", response_model=AuditListResponse)
async def read_audit_events(
    employee: CurrentEmployee,
    session: Annotated[AsyncSession, Depends(get_session)],
    trace_id: str | None = Query(default=None, max_length=64),
    actor: str | None = Query(default=None, max_length=255),
    action: str | None = Query(default=None, max_length=100),
    subject_type: str | None = Query(default=None, max_length=60),
    subject_id: str | None = Query(default=None, max_length=100),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> AuditListResponse:
    require_audit_scope(employee)
    rows = await list_audit_events(
        session,
        trace_id=trace_id,
        actor=actor,
        action=action,
        subject_type=subject_type,
        subject_id=subject_id,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    items = [AuditEventView.model_validate(row) for row in rows]
    return AuditListResponse(
        items=items,
        count=len(items),
        limit=limit,
        offset=offset,
    )
