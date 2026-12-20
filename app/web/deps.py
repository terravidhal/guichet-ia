"""Cookie session, CSRF protection and shared helpers for the web console."""

from __future__ import annotations

import secrets
import uuid
from typing import cast

from fastapi import Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthenticatedEmployee
from app.core.config import Settings
from app.core.security import (
    InvalidTokenError,
    Scope,
    decode_access_token,
    scopes_for_role,
)
from app.db.models import Employee

SESSION_COOKIE = "guichet_session"
CSRF_COOKIE = "guichet_csrf"
CSRF_HEADER = "X-CSRF-Token"


class ConsoleAccessError(Exception):
    """Raised when the web console is disabled by configuration."""


def app_settings(request: Request) -> Settings:
    settings = cast(Settings, request.app.state.settings)
    if not settings.console_enabled:
        raise ConsoleAccessError("Console disabled")
    return settings


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_token_for_request(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get(CSRF_COOKIE)
    if existing:
        return existing, False
    return new_csrf_token(), True


def verify_csrf(request: Request, provided: str | None) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE)
    if not cookie or not provided:
        return False
    return secrets.compare_digest(cookie, provided.strip())


def set_csrf_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=CSRF_COOKIE,
        value=token,
        max_age=max(settings.auth_refresh_token_ttl_seconds, 3600),
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def set_session_cookies(
    response: Response, *, access_token: str, expires_in: int, settings: Settings
) -> str:
    csrf_token = new_csrf_token()
    response.set_cookie(
        key=SESSION_COOKIE,
        value=access_token,
        max_age=expires_in,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )
    set_csrf_cookie(response, csrf_token, settings)
    return csrf_token


def clear_session_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        key=CSRF_COOKIE,
        path="/",
        secure=settings.auth_cookie_secure,
        samesite="lax",
    )


async def read_web_employee(
    request: Request,
    session: AsyncSession,
    settings: Settings,
) -> AuthenticatedEmployee | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    try:
        payload = decode_access_token(token, settings)
        user_id = uuid.UUID(payload.sub)
    except (InvalidTokenError, ValueError):
        return None
    employee = await session.get(Employee, user_id)
    if employee is None or not employee.active:
        return None
    current_role_scopes = scopes_for_role(employee.role)
    granted = [
        scope
        for scope in Scope
        if scope.value in payload.scopes and scope in current_role_scopes
    ]
    if not granted:
        return None
    request.state.employee_id = str(employee.id)
    return AuthenticatedEmployee(
        id=employee.id,
        email=employee.email,
        full_name=employee.full_name,
        role=employee.role,
        agency_id=employee.agency_id,
        scopes=granted,
    )


def safe_next_url(value: str | None) -> str:
    if not value or not value.startswith("/ui/") or value.startswith("//"):
        return "/ui/"
    return value
