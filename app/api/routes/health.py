"""Health, readiness and Prometheus metrics endpoints."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import secrets
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.session import check_database, get_schema_revision

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    llm_mode: str


class ReadyResponse(BaseModel):
    status: str
    service: str
    version: str
    llm_mode: str
    components: dict[str, str]


def _live_payload(settings: Settings) -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=settings.otel_service_name,
        version=settings.app_version,
        llm_mode=settings.llm_mode,
    )


@router.get("/health", response_model=HealthResponse)
@router.get("/health/live", response_model=HealthResponse)
async def liveness(request: Request) -> HealthResponse:
    settings = cast(Settings, request.app.state.settings)
    return _live_payload(settings)


async def _check_database_component(
    engine: AsyncEngine, expected_revision: str | None
) -> str:
    try:
        async with asyncio.timeout(3.0):
            if not await check_database(engine):
                return "unavailable"
            revision = await get_schema_revision(engine)
    except Exception:
        return "unavailable"
    if expected_revision is not None and revision != expected_revision:
        return "outdated"
    if revision is None:
        return "unavailable"
    return "ok"


async def _check_redis_component(redis: Redis, timeout_seconds: float) -> str:
    try:
        async with asyncio.timeout(timeout_seconds):
            pong = await redis.ping()
    except Exception:
        return "unavailable"
    return "ok" if pong else "unavailable"


@router.get("/health/ready", response_model=ReadyResponse)
async def readiness(request: Request) -> JSONResponse:
    app_state = request.app.state
    settings = cast(Settings, app_state.settings)
    expected_revision = cast(str | None, app_state.expected_schema_revision)
    database_component, redis_component = await asyncio.gather(
        _check_database_component(cast(AsyncEngine, app_state.engine), expected_revision),
        _check_redis_component(
            cast(Redis, app_state.redis), settings.redis_socket_timeout_seconds
        ),
    )
    components = {"database": database_component, "redis": redis_component}
    is_ready = all(value == "ok" for value in components.values())
    payload: dict[str, Any] = {
        "status": "ok" if is_ready else "unavailable",
        "service": settings.otel_service_name,
        "version": settings.app_version,
        "llm_mode": settings.llm_mode,
        "components": components,
    }
    if not is_ready:
        logger.warning("readiness_failed", extra={"components": components})
    return JSONResponse(
        status_code=(
            status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        content=payload,
    )


def _network_allowed(client_host: str, allowed_networks: str) -> bool:
    try:
        address = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    for raw in allowed_networks.split(","):
        candidate = raw.strip()
        if not candidate:
            continue
        try:
            network = ipaddress.ip_network(candidate, strict=False)
        except ValueError:
            continue
        if address in network:
            return True
    return False


def authorize_metrics(
    settings: Settings,
    *,
    client_host: str | None,
    headers: dict[str, str],
) -> None:
    """Allow /metrics with a valid token, or only from internal direct callers."""
    token = settings.metrics_token.get_secret_value().strip()
    lowered = {key.lower(): value for key, value in headers.items()}
    if token:
        provided = ""
        authorization = lowered.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()
        if not provided:
            provided = lowered.get("x-metrics-token", "").strip()
        if not provided or not secrets.compare_digest(provided, token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Jeton de métriques requis ou invalide.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return
    if any(
        lowered.get(header)
        for header in ("x-forwarded-for", "x-real-ip", "forwarded")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Métriques accessibles uniquement en réseau interne.",
        )
    host = client_host or ""
    if not host or not _network_allowed(host, settings.metrics_allowed_networks):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Métriques accessibles uniquement en réseau interne.",
        )


async def metrics_endpoint(request: Request) -> Response:
    settings = cast(Settings, request.app.state.settings)
    if not settings.metrics_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    client_host = request.client.host if request.client is not None else None
    authorize_metrics(
        settings,
        client_host=client_host,
        headers=dict(request.headers),
    )
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
