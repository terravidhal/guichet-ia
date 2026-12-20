"""API dependencies: authentication, permission recalculation and rate limiting."""

from __future__ import annotations

import uuid
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.rate_limit import (
    RateLimitBackendError,
    RateLimiter,
    RateLimitExceededError,
)
from app.core.security import (
    InvalidTokenError,
    Scope,
    decode_access_token,
    scopes_for_role,
)
from app.db.models import Employee

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)


class AuthenticatedEmployee(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    agency_id: str | None
    scopes: list[Scope]


def rate_limit_headers(result_limit: int, remaining: int, reset: int) -> dict[str, str]:
    return {
        "RateLimit-Limit": str(result_limit),
        "RateLimit-Remaining": str(remaining),
        "RateLimit-Reset": str(reset),
    }


def rate_limit_exception(exc: RateLimitExceededError) -> HTTPException:
    result = exc.result
    headers = rate_limit_headers(result.limit, result.remaining, result.retry_after)
    headers["Retry-After"] = str(result.retry_after)
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Trop de requêtes, veuillez patienter.",
        headers=headers,
    )


def backend_unavailable_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Service de protection temporairement indisponible.",
    )


def get_app_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_limiter(request: Request) -> RateLimiter:
    return cast(RateLimiter, request.app.state.rate_limiter)


async def get_current_employee(
    request: Request,
    response: Response,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    limiter: Annotated[RateLimiter, Depends(get_limiter)],
) -> AuthenticatedEmployee:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Jeton d'authentification invalide ou expiré.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise credentials_error
    try:
        payload = decode_access_token(token, settings)
    except InvalidTokenError as exc:
        raise credentials_error from exc
    try:
        user_id = uuid.UUID(payload.sub)
    except ValueError as exc:
        raise credentials_error from exc
    factory = cast(
        async_sessionmaker[AsyncSession], request.app.state.session_factory
    )
    async with factory() as session:
        employee = await session.get(Employee, user_id)
        if employee is None or not employee.active:
            raise credentials_error

    current_role_scopes = scopes_for_role(employee.role)
    granted = [
        scope
        for scope in Scope
        if scope.value in payload.scopes and scope in current_role_scopes
    ]
    request.state.employee_id = str(employee.id)

    try:
        result = await limiter.check(str(employee.id), scope="api")
    except RateLimitExceededError as exc:
        raise rate_limit_exception(exc) from exc
    except RateLimitBackendError as exc:
        raise backend_unavailable_exception() from exc
    for header, value in rate_limit_headers(
        result.limit, result.remaining, result.retry_after
    ).items():
        response.headers[header] = value

    return AuthenticatedEmployee(
        id=employee.id,
        email=employee.email,
        full_name=employee.full_name,
        role=employee.role,
        agency_id=employee.agency_id,
        scopes=granted,
    )


CurrentEmployee = Annotated[AuthenticatedEmployee, Depends(get_current_employee)]
