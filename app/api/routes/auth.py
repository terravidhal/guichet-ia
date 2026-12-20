"""OAuth2 password flow with short-lived JWT access tokens."""

from __future__ import annotations

import asyncio
import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    AuthenticatedEmployee,
    CurrentEmployee,
    backend_unavailable_exception,
    get_app_settings,
    get_limiter,
    rate_limit_exception,
    rate_limit_headers,
)
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.logging import get_trace_id
from app.core.rate_limit import (
    RateLimitBackendError,
    RateLimiter,
    RateLimitExceededError,
)
from app.core.security import (
    InvalidScopeError,
    Scope,
    create_access_token,
    parse_requested_scopes,
    scopes_for_role,
    verify_password,
)
from app.db.models import Employee, utcnow
from app.db.session import get_session

router = APIRouter(prefix="/auth", tags=["auth"])


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    scope: str


@router.post("/token", response_model=TokenResponse)
async def issue_token(
    request: Request,
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    limiter: Annotated[RateLimiter, Depends(get_limiter)],
) -> TokenResponse:
    client_ip = request.client.host if request.client else "unknown"
    try:
        limit_result = await limiter.check(f"ip:{client_ip}", scope="auth")
    except RateLimitExceededError as exc:
        raise rate_limit_exception(exc) from exc
    except RateLimitBackendError as exc:
        raise backend_unavailable_exception() from exc
    for header, value in rate_limit_headers(
        limit_result.limit, limit_result.remaining, limit_result.retry_after
    ).items():
        response.headers[header] = value

    email = form_data.username.strip().lower()
    result = await session.execute(select(Employee).where(Employee.email == email))
    employee = result.scalar_one_or_none()

    password_valid = (
        employee is not None
        and employee.active
        and await asyncio.to_thread(
            verify_password, form_data.password, employee.password_hash
        )
    )
    if employee is None or not password_valid:
        email_digest = hashlib.sha256(email.encode("utf-8")).hexdigest()[:16]
        await record_audit_event(
            session,
            actor="anonymous",
            action="auth.login_failed",
            subject_type="employee",
            subject_id=email_digest,
            payload={"reason": "invalid_credentials"},
            trace_id=get_trace_id(),
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identifiants invalides.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    allowed_scopes = scopes_for_role(employee.role)
    if form_data.scopes:
        try:
            granted = parse_requested_scopes(form_data.scopes, allowed_scopes)
        except InvalidScopeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Scopes demandés invalides ou non autorisés.",
            ) from exc
    else:
        granted = [scope for scope in Scope if scope in allowed_scopes]

    token, expires_in = create_access_token(
        user_id=str(employee.id),
        email=employee.email,
        role=employee.role,
        agency_id=employee.agency_id,
        scopes=[scope.value for scope in granted],
        settings=settings,
    )
    employee.last_login_at = utcnow()
    await session.flush()
    await record_audit_event(
        session,
        actor=str(employee.id),
        action="auth.login_succeeded",
        subject_type="employee",
        subject_id=str(employee.id),
        payload={"role": employee.role, "scopes": [scope.value for scope in granted]},
        trace_id=get_trace_id(),
    )
    await session.commit()
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        scope=" ".join(scope.value for scope in granted),
    )


@router.get("/me")
async def read_me(employee: CurrentEmployee) -> AuthenticatedEmployee:
    return employee
