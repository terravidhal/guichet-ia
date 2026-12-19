"""Security helpers: password hashing, JWT access tokens and role scopes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.config import Settings


class Scope(StrEnum):
    AGENT = "agent"
    SUPERVISEUR = "superviseur"
    ADMIN = "admin"


ALL_SCOPES: frozenset[Scope] = frozenset(Scope)

ROLE_SCOPES: dict[str, frozenset[Scope]] = {
    "agent_support": frozenset({Scope.AGENT}),
    "agent_agence": frozenset({Scope.AGENT}),
    "responsable_agence": frozenset({Scope.AGENT, Scope.SUPERVISEUR}),
    "superviseur_support": frozenset({Scope.AGENT, Scope.SUPERVISEUR}),
    "conformite": frozenset({Scope.AGENT, Scope.SUPERVISEUR}),
    "auditeur": frozenset({Scope.SUPERVISEUR}),
    "admin": frozenset({Scope.ADMIN}),
}

_password_hasher = PasswordHasher()


class InvalidScopeError(Exception):
    """Raised when a client requests an unknown or unauthorized scope."""


def scopes_for_role(role: str) -> frozenset[Scope]:
    """Scopes granted to a role, always recalculated server-side."""
    return ROLE_SCOPES.get(role, frozenset())


def parse_requested_scopes(
    requested: list[str], allowed: frozenset[Scope]
) -> list[Scope]:
    parsed: list[Scope] = []
    for raw in requested:
        try:
            scope = Scope(raw)
        except ValueError as exc:
            raise InvalidScopeError("Unknown scope") from exc
        if scope not in allowed:
            raise InvalidScopeError("Scope not allowed for this role")
        parsed.append(scope)
    return parsed


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


class TokenPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sub: str
    email: str
    role: str
    agency_id: str | None = None
    scopes: list[str]
    iss: str
    aud: str
    iat: int
    exp: int
    jti: str


class InvalidTokenError(Exception):
    """Raised when a bearer token cannot be trusted."""


def create_access_token(
    *,
    user_id: str,
    email: str,
    role: str,
    agency_id: str | None,
    scopes: list[str],
    settings: Settings,
    now: datetime | None = None,
) -> tuple[str, int]:
    issued_at = now or datetime.now(UTC)
    expires_at = issued_at + timedelta(seconds=settings.auth_access_token_ttl_seconds)
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "role": role,
        "agency_id": agency_id,
        "scopes": scopes,
        "iss": settings.auth_jwt_issuer,
        "aud": settings.auth_jwt_audience,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(
        payload,
        settings.auth_jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    return token, settings.auth_access_token_ttl_seconds


def decode_access_token(token: str, settings: Settings) -> TokenPayload:
    try:
        raw = jwt.decode(
            token,
            settings.auth_jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=settings.auth_jwt_audience,
            issuer=settings.auth_jwt_issuer,
            options={"require": ["sub", "exp", "iat", "iss", "aud", "jti"]},
        )
        return TokenPayload.model_validate(raw)
    except (jwt.InvalidTokenError, ValidationError) as exc:
        raise InvalidTokenError("Invalid or expired access token") from exc
