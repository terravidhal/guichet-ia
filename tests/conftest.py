"""Shared pytest fixtures: dedicated test database, seeded app and network guard."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
import redis as sync_redis
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.main import create_app
from app.core.config import Settings, get_settings
from app.db.seed import seed_database
from app.db.session import create_db_engine, create_session_factory

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_DB_NAME = "guichet_ia_test"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _asyncpg_dsn(url: str) -> str:
    parts = urlsplit(url)
    scheme = "postgresql" if parts.scheme.startswith("postgresql") else parts.scheme
    return urlunsplit(parts._replace(scheme=scheme))


def _with_database(url: str, database: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{database}"))


def _recreate_database(base_url: str, database_name: str) -> None:
    async def _run() -> None:
        admin_dsn = _asyncpg_dsn(base_url)
        connection = await asyncpg.connect(admin_dsn)
        try:
            await connection.execute(
                f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'
            )
            await connection.execute(f'CREATE DATABASE "{database_name}"')
        finally:
            await connection.close()

    asyncio.run(_run())


def _drop_database(base_url: str, database_name: str) -> None:
    async def _run() -> None:
        connection = await asyncpg.connect(_asyncpg_dsn(base_url))
        try:
            await connection.execute(
                f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'
            )
        finally:
            await connection.close()

    asyncio.run(_run())


def run_alembic(database_url: str, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    env["APP_ENV"] = "test"
    env["ENV_FILE"] = "/dev/null"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(PROJECT_ROOT / "alembic.ini"), *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Alembic failed: {result.stderr.strip()}")


@pytest.fixture(scope="session", autouse=True)
def block_external_network() -> Iterator[None]:
    original_connect = socket.socket.connect

    def guarded_connect(
        sock: socket.socket, address: tuple[str, int] | str
    ) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in LOOPBACK_HOSTS:
            raise RuntimeError(f"External network access blocked in tests: {host}")
        original_connect(sock, address)

    setattr(socket.socket, "connect", guarded_connect)  # noqa: B010
    try:
        yield
    finally:
        setattr(socket.socket, "connect", original_connect)  # noqa: B010


@pytest.fixture(scope="session")
def base_settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
def test_database_url(base_settings: Settings) -> Iterator[str]:
    external_url = os.environ.get("TEST_DATABASE_URL")
    derived = external_url is None
    if external_url is not None:
        database_url = external_url
    else:
        database_url = _with_database(
            base_settings.async_database_url, TEST_DB_NAME
        )
        _recreate_database(base_settings.async_database_url, TEST_DB_NAME)
    run_alembic(database_url, "upgrade", "head")
    yield database_url
    if derived:
        _drop_database(base_settings.async_database_url, TEST_DB_NAME)


def _isolated_redis_url(url: str, database: int = 15) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{database}"))


@pytest.fixture(scope="session")
def test_settings(base_settings: Settings, test_database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=test_database_url,
        redis_url=_isolated_redis_url(base_settings.redis_url),
        auth_jwt_secret="pytest-only-secret-value-32-chars-minimum",
        log_level="WARNING",
        embedding_local_files_only=True,
        embedding_warmup_on_startup=False,
        rate_limit_requests_per_minute=600,
        rate_limit_burst=1000,
        seed_agent_email=base_settings.seed_agent_email,
        seed_agent_password=base_settings.seed_agent_password.get_secret_value(),
        seed_supervisor_email=base_settings.seed_supervisor_email,
        seed_supervisor_password=base_settings.seed_supervisor_password.get_secret_value(),
        seed_admin_email=base_settings.seed_admin_email,
        seed_admin_password=base_settings.seed_admin_password.get_secret_value(),
    )


@pytest.fixture(scope="session", autouse=True)
def seeded_test_database(test_settings: Settings) -> None:
    redis_client = sync_redis.Redis.from_url(test_settings.redis_url)
    try:
        redis_client.flushdb()
    finally:
        redis_client.close()

    async def _seed() -> None:
        engine = create_db_engine(test_settings)
        factory = create_session_factory(engine)
        try:
            await seed_database(test_settings, factory)
        finally:
            await engine.dispose()

    asyncio.run(_seed())


@pytest_asyncio.fixture
async def app(test_settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(test_settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as http:
        yield http


@pytest_asyncio.fixture
async def db_session(app: FastAPI) -> AsyncIterator[AsyncSession]:
    factory = app.state.session_factory
    async with factory() as session:
        yield session
