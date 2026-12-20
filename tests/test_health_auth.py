"""Health, readiness, metrics, OAuth2 token flow and per-user rate limiting."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.main import create_app
from app.api.routes.health import authorize_metrics
from app.core.config import Settings
from app.core.redis import close_redis, create_redis
from app.db.models import AuditEvent


async def _login(
    client: httpx.AsyncClient,
    email: str,
    password: str,
    scope: str | None = None,
) -> httpx.Response:
    data: dict[str, str] = {"username": email, "password": password}
    if scope is not None:
        data["scope"] = scope
    return await client.post("/auth/token", data=data)


async def test_health_live_ready_and_metrics(client: httpx.AsyncClient) -> None:
    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    assert live.json()["llm_mode"] == "demo"
    assert live.headers["x-request-id"]
    assert live.headers["x-trace-id"]

    alias = await client.get("/health")
    assert alias.status_code == 200
    assert alias.json()["service"] == "guichet-ia"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ok"
    assert body["components"] == {"database": "ok", "redis": "ok"}

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "guichet_http_requests_total" in metrics.text


async def test_oauth2_password_flow_and_me(
    client: httpx.AsyncClient, test_settings: Settings
) -> None:
    response = await _login(
        client,
        test_settings.seed_agent_email,
        test_settings.seed_agent_password.get_secret_value(),
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] == test_settings.auth_access_token_ttl_seconds
    assert payload["scope"] == "agent"
    assert response.headers["ratelimit-limit"]

    me = await client.get(
        "/auth/me", headers={"Authorization": f"Bearer {payload['access_token']}"}
    )
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == test_settings.seed_agent_email
    assert body["role"] == "agent_support"
    assert body["scopes"] == ["agent"]
    assert me.headers["ratelimit-remaining"]


async def test_supervisor_can_request_agent_and_supervisor_scopes(
    client: httpx.AsyncClient, test_settings: Settings
) -> None:
    response = await _login(
        client,
        test_settings.seed_supervisor_email,
        test_settings.seed_supervisor_password.get_secret_value(),
        scope="agent superviseur",
    )
    assert response.status_code == 200
    assert response.json()["scope"] == "agent superviseur"

    forbidden = await _login(
        client,
        test_settings.seed_agent_email,
        test_settings.seed_agent_password.get_secret_value(),
        scope="superviseur",
    )
    assert forbidden.status_code == 400
    unknown = await _login(
        client,
        test_settings.seed_agent_email,
        test_settings.seed_agent_password.get_secret_value(),
        scope="does-not-exist",
    )
    assert unknown.status_code == 400


async def test_invalid_credentials_are_rejected_and_audited(
    client: httpx.AsyncClient, db_session: AsyncSession, test_settings: Settings
) -> None:
    response = await _login(
        client, test_settings.seed_agent_email, "definitely-wrong-password"
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    count = await db_session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(AuditEvent.action == "auth.login_failed")
    )
    assert int(count or 0) >= 1


async def test_missing_or_invalid_token_is_rejected(client: httpx.AsyncClient) -> None:
    assert (await client.get("/auth/me")).status_code == 401
    invalid = await client.get(
        "/auth/me", headers={"Authorization": "Bearer not-a-token"}
    )
    assert invalid.status_code == 401
    assert invalid.headers["www-authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_per_user_rate_limit_returns_429(
    test_settings: Settings,
) -> None:
    limited_settings = test_settings.model_copy(
        update={"rate_limit_requests_per_minute": 60, "rate_limit_burst": 2}
    )
    application = create_app(limited_settings)
    redis_client = create_redis(limited_settings)
    email = limited_settings.seed_agent_email
    employee_id = uuid.uuid5(uuid.NAMESPACE_URL, f"mailto:{email}")
    api_key = f"guichet:rate:api:{employee_id}"
    auth_key = "guichet:rate:auth:ip:127.0.0.1"
    try:
        await redis_client.delete(api_key, auth_key)
        async with application.router.lifespan_context(application):
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                token_response = await _login(
                    client,
                    email,
                    limited_settings.seed_agent_password.get_secret_value(),
                )
                assert token_response.status_code == 200
                headers = {
                    "Authorization": f"Bearer {token_response.json()['access_token']}"
                }
                first = await client.get("/auth/me", headers=headers)
                second = await client.get("/auth/me", headers=headers)
                third = await client.get("/auth/me", headers=headers)
                assert first.status_code == 200
                assert first.headers["ratelimit-limit"] == "2"
                assert first.headers["ratelimit-remaining"] == "1"
                assert second.status_code == 200
                assert second.headers["ratelimit-remaining"] == "0"
                assert third.status_code == 429
                assert third.headers["retry-after"]
                assert third.headers["ratelimit-limit"] == "2"
    finally:
        await redis_client.delete(api_key, auth_key)
        await close_redis(redis_client)


async def test_readiness_is_503_when_redis_is_down(test_settings: Settings) -> None:
    broken_settings = test_settings.model_copy(
        update={
            "redis_url": "redis://127.0.0.1:1/0",
            "redis_socket_timeout_seconds": 0.2,
        }
    )
    application: FastAPI = create_app(broken_settings)
    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            live = await client.get("/health/live")
            assert live.status_code == 200
            ready = await client.get("/health/ready")
            assert ready.status_code == 503
            body: dict[str, Any] = ready.json()
            assert body["status"] == "unavailable"
            assert body["components"]["database"] == "ok"
            assert body["components"]["redis"] == "unavailable"


def test_metrics_access_token_or_internal_network_only() -> None:
    internal = Settings(
        _env_file=None,
        metrics_token="",
        metrics_allowed_networks="10.0.0.0/8,127.0.0.1/32",
    )
    authorize_metrics(internal, client_host="10.1.2.3", headers={})
    with pytest.raises(HTTPException) as external:
        authorize_metrics(internal, client_host="8.8.8.8", headers={})
    assert external.value.status_code == 403
    with pytest.raises(HTTPException) as proxied:
        authorize_metrics(
            internal,
            client_host="10.1.2.3",
            headers={"x-forwarded-for": "203.0.113.10"},
        )
    assert proxied.value.status_code == 403

    secured = Settings(
        _env_file=None,
        metrics_token=SecretStr("metrics-secret-token"),
    )
    with pytest.raises(HTTPException) as missing:
        authorize_metrics(secured, client_host="10.0.0.5", headers={})
    assert missing.value.status_code == 401
    with pytest.raises(HTTPException) as wrong:
        authorize_metrics(
            secured,
            client_host="10.0.0.5",
            headers={"authorization": "Bearer wrong"},
        )
    assert wrong.value.status_code == 401
    authorize_metrics(
        secured,
        client_host="203.0.113.5",
        headers={"authorization": "Bearer metrics-secret-token"},
    )
    authorize_metrics(
        secured,
        client_host="203.0.113.5",
        headers={"x-metrics-token": "metrics-secret-token"},
    )
