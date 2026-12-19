"""Password hashing, JWT tokens and scope parsing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.core.security import (
    InvalidScopeError,
    InvalidTokenError,
    Scope,
    create_access_token,
    decode_access_token,
    hash_password,
    parse_requested_scopes,
    scopes_for_role,
    verify_password,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        auth_jwt_secret="unit-test-secret-value-32-characters-min",
        auth_jwt_issuer="guichet-ia",
        auth_jwt_audience="guichet-ia-internal",
        auth_access_token_ttl_seconds=900,
    )


def test_password_hash_roundtrip() -> None:
    password = "Demo-Agent-2026!"
    hashed = hash_password(password)
    assert hashed != password
    assert hashed.startswith("$argon2")
    assert verify_password(password, hashed)
    assert not verify_password("wrong-password", hashed)
    assert not verify_password(password, "not-a-hash")


def test_access_token_roundtrip_and_claim_validation() -> None:
    settings = _settings()
    token, ttl = create_access_token(
        user_id="00000000-0000-0000-0000-000000000001",
        email="agent@paridemo.test",
        role="agent_support",
        agency_id="AG-IDF-01",
        scopes=["agent"],
        settings=settings,
    )
    assert ttl == 900
    payload = decode_access_token(token, settings)
    assert payload.sub == "00000000-0000-0000-0000-000000000001"
    assert payload.scopes == ["agent"]
    assert payload.iss == "guichet-ia"
    assert payload.aud == "guichet-ia-internal"


def test_expired_token_is_rejected() -> None:
    settings = _settings()
    token, _ = create_access_token(
        user_id="00000000-0000-0000-0000-000000000001",
        email="agent@paridemo.test",
        role="agent_support",
        agency_id=None,
        scopes=["agent"],
        settings=settings,
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, settings)


def test_token_signed_with_another_secret_is_rejected() -> None:
    token, _ = create_access_token(
        user_id="u1",
        email="agent@paridemo.test",
        role="agent_support",
        agency_id=None,
        scopes=["agent"],
        settings=_settings(),
    )
    other = Settings(
        _env_file=None,
        auth_jwt_secret="another-secret-value-with-32-characters",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token, other)


def test_role_scopes_and_requested_scope_validation() -> None:
    assert scopes_for_role("agent_support") == frozenset({Scope.AGENT})
    assert scopes_for_role("superviseur_support") == frozenset(
        {Scope.AGENT, Scope.SUPERVISEUR}
    )
    assert scopes_for_role("admin") == frozenset({Scope.ADMIN})
    assert scopes_for_role("unknown") == frozenset()

    allowed = scopes_for_role("superviseur_support")
    assert parse_requested_scopes(["agent"], allowed) == [Scope.AGENT]
    with pytest.raises(InvalidScopeError):
        parse_requested_scopes(["admin"], allowed)
    with pytest.raises(InvalidScopeError):
        parse_requested_scopes(["does-not-exist"], allowed)
