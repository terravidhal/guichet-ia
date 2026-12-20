"""FastAPI application factory (stateless API)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from redis.asyncio import Redis

from app.agents.approvals import ApprovalService
from app.agents.checkpoint import create_checkpointer
from app.agents.graph import AgentDeps, build_agent_graph
from app.agents.llm import build_brain
from app.agents.service import AgentService
from app.agents.tools import ToolRegistry
from app.api.middleware import ObservabilityMiddleware
from app.api.routes import approvals, ask, audit, auth, chat, health
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimiter
from app.core.redis import close_redis, create_redis
from app.core.telemetry import setup_telemetry
from app.db.session import create_db_engine, create_session_factory
from app.rag.cache import RagAnswerCache
from app.rag.embeddings import LocalEmbedder
from app.rag.service import RagService
from app.web.routes import STATIC_DIR, public_router, root_router
from app.web.routes import router as web_router

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _expected_schema_revision() -> str | None:
    ini_path = PROJECT_ROOT / "alembic.ini"
    if not ini_path.exists():
        return None
    config = AlembicConfig(str(ini_path))
    config.set_main_option("script_location", str(PROJECT_ROOT / "app/db/migrations"))
    script = ScriptDirectory.from_config(config)
    return script.get_current_head()


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    configure_logging(app_settings)
    tracer = setup_telemetry(app_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_db_engine(app_settings)
        session_factory = create_session_factory(engine)
        redis_client: Redis = create_redis(app_settings)
        rate_limiter = RateLimiter(
            redis_client,
            requests_per_minute=app_settings.rate_limit_requests_per_minute,
            burst=app_settings.rate_limit_burst,
        )
        embedder = LocalEmbedder(app_settings)
        if app_settings.embedding_warmup_on_startup:
            await embedder.warmup()
        rag_service = RagService(
            app_settings,
            session_factory,
            embedder,
            RagAnswerCache(redis_client, app_settings),
            redis=redis_client,
        )
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.redis = redis_client
        app.state.rate_limiter = rate_limiter
        app.state.embedder = embedder
        app.state.rag_service = rag_service
        checkpointer = await create_checkpointer(app_settings)
        registry = ToolRegistry(app_settings, session_factory, redis_client)
        approval_service = ApprovalService(app_settings, session_factory)
        deps = AgentDeps(
            settings=app_settings,
            session_factory=session_factory,
            rag_service=rag_service,
            registry=registry,
            approvals=approval_service,
            brain=build_brain(app_settings, redis_client),
        )
        graph = build_agent_graph(deps, checkpointer.saver)
        app.state.registry = registry
        app.state.approvals = approval_service
        app.state.agent_graph = graph
        app.state.agent_service = AgentService(
            app_settings, session_factory, graph, approval_service, redis_client
        )
        try:
            yield
        finally:
            await checkpointer.close()
            embedder.close()
            await engine.dispose()
            await close_redis(redis_client)

    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        description="Assistant interne fictif de l'opérateur PariDemo.",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.expected_schema_revision = _expected_schema_revision()
    app.add_middleware(
        ObservabilityMiddleware,
        tracer=tracer,
        metrics_enabled=app_settings.metrics_enabled,
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(ask.router)
    app.include_router(chat.router)
    app.include_router(approvals.router)
    app.include_router(audit.router)
    app.include_router(public_router)
    app.mount(
        "/ui/static",
        StaticFiles(directory=str(STATIC_DIR)),
        name="web_static",
    )
    if app_settings.console_enabled:
        app.include_router(root_router)
        app.include_router(web_router)
    app.add_api_route(
        app_settings.metrics_path,
        health.metrics_endpoint,
        methods=["GET"],
        include_in_schema=False,
    )
    return app


app = create_app()
