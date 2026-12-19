"""Settings tests (no secret values are ever printed)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_dev_settings_normalize_async_database_url() -> None:
    settings = Settings()
    assert settings.async_database_url.startswith("postgresql+asyncpg://")
    assert settings.redis_url.startswith("redis://")
    assert settings.app_name == "Guichet IA"


def test_llm_mode_is_demo_without_key_and_live_with_key() -> None:
    demo = Settings(_env_file=None, llm_api_key="")
    assert demo.llm_mode == "demo"
    live = Settings(_env_file=None, llm_api_key="sk-test-not-a-real-key")
    assert live.llm_mode == "live"
    assert "sk-test-not-a-real-key" not in repr(live)


def test_psycopg_url_is_normalized_to_asyncpg() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@localhost:5432/guichet",
    )
    assert settings.async_database_url == (
        "postgresql+asyncpg://user:pass@localhost:5432/guichet"
    )


def test_production_rejects_dummy_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            auth_jwt_secret="change-me-dummy-secret",
        )
    strong = Settings(
        _env_file=None,
        app_env="production",
        auth_jwt_secret="a-strong-production-secret-with-more-than-32-chars",
    )
    assert strong.app_env == "production"


def test_unsupported_database_scheme_is_rejected() -> None:
    settings = Settings(_env_file=None, database_url="mysql://localhost/db")
    with pytest.raises(ValueError):
        _ = settings.async_database_url
