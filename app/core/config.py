"""Application-wide Pydantic settings loaded from the environment (12-factor)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILES: tuple[str, ...] = (os.getenv("ENV_FILE", ".env.dev"), ".env")


class Settings(BaseSettings):
    """Runtime configuration. Secrets are wrapped in SecretStr and never logged."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    app_name: str = "Guichet IA"
    app_version: str = "0.2.0"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+asyncpg://guichet:guichet@localhost:5432/guichet_ia"
    db_pool_size: int = 8
    db_max_overflow: int = 12
    db_pool_timeout_seconds: float = 30.0
    db_pool_recycle_seconds: int = 1800
    db_pool_pre_ping: bool = False
    db_statement_timeout_ms: int = 5000
    db_lock_timeout_ms: int = 4000

    redis_url: str = "redis://localhost:6379/0"
    redis_socket_timeout_seconds: float = 2.0
    arq_queue_name: str = "guichet:jobs"
    arq_max_jobs: int = 10
    arq_job_timeout_seconds: int = 600
    arq_max_tries: int = 3

    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_cache_dir: str = ".cache/fastembed"
    embedding_dimensions: int = 384
    embedding_local_files_only: bool = False
    embedding_threads: int = 1
    embedding_warmup_on_startup: bool = True

    corpus_dir: str = "corpus"
    chunk_max_chars: int = 1200
    chunk_overlap_chars: int = 200
    retrieval_top_k: int = 6
    retrieval_candidate_limit: int = 40
    retrieval_min_score: float = 0.20
    retrieval_supported_min_vector_score: float = 0.35
    retrieval_min_lexical_coverage: float = 0.34
    retrieval_strong_vector_score: float = 0.65
    retrieval_rrf_k: int = 60
    retrieval_cache_ttl_seconds: int = 300

    llm_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "deepseek-v4.1-flash"
    llm_timeout_seconds: float = 40.0
    llm_max_retries: int = 2
    llm_backoff_base_seconds: float = 0.5
    llm_backoff_max_seconds: float = 4.0
    llm_max_output_tokens: int = Field(default=1200, ge=800)
    # Provider-specific extras, kept out of the code so any OpenAI-compatible API
    # works: fields merged into every request body (DeepSeek: no thinking step,
    # 1.2 s per call) and extra request headers (JSON objects in the environment).
    llm_extra_body: dict[str, Any] = Field(
        default_factory=lambda: {"thinking": {"type": "disabled"}}
    )
    llm_extra_headers: dict[str, str] = Field(default_factory=dict)
    llm_daily_quota: int = Field(default=200, ge=1)
    llm_user_daily_quota: int = Field(default=50, ge=1)
    llm_fallback_base_url: str = ""
    llm_fallback_api_key: SecretStr = SecretStr("")
    llm_fallback_model: str = ""
    llm_circuit_failure_threshold: int = 5
    llm_circuit_recovery_seconds: int = 30
    llm_circuit_half_open_max_calls: int = 1
    demo_llm_latency_ms: int = 0

    auth_jwt_issuer: str = "guichet-ia"
    auth_jwt_audience: str = "guichet-ia-internal"
    auth_jwt_secret: SecretStr = SecretStr("change-me-dummy-secret")
    auth_access_token_ttl_seconds: int = 900
    auth_refresh_token_ttl_seconds: int = 28800
    auth_cookie_secure: bool = False

    rate_limit_requests_per_minute: int = 60
    rate_limit_llm_per_minute: int = 20
    rate_limit_ingest_per_minute: int = 5
    rate_limit_burst: int = 10

    approval_ttl_hours: int = 24
    idempotency_ttl_hours: int = 72
    tool_max_calls_per_run: int = 4
    agent_max_iterations: int = 6
    agent_router_confidence_threshold: float = 0.60
    agent_checkpoint_pool_size: int = 12
    agent_history_limit: int = 10
    agent_request_timeout_seconds: float = 60.0

    audit_retention_days: int = Field(default=1826, ge=1)
    audit_partition_months_ahead: int = Field(default=2, ge=0, le=24)
    audit_archive_enabled: bool = False
    audit_archive_path: str = ""

    otel_service_name: str = "guichet-ia"
    otel_resource_environment: str = "development"
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    otel_exporter_otlp_insecure: bool = True
    metrics_enabled: bool = True
    metrics_path: str = "/metrics"
    metrics_token: SecretStr = SecretStr("")
    metrics_allowed_networks: str = "127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

    console_enabled: bool = True
    console_show_demo_banner: bool = True
    public_demo: bool = True
    seed_on_startup: bool = False

    seed_agent_email: str = "agent@paridemo.test"
    seed_agent_password: SecretStr = SecretStr("Demo-Agent-2026!")
    seed_supervisor_email: str = "superviseur@paridemo.test"
    seed_supervisor_password: SecretStr = SecretStr("Demo-Superviseur-2026!")
    seed_admin_email: str = "admin@paridemo.test"
    seed_admin_password: SecretStr = SecretStr("Demo-Admin-2026!")

    @model_validator(mode="after")
    def _reject_insecure_production_secret(self) -> Settings:
        if self.app_env.lower() == "production":
            secret = self.auth_jwt_secret.get_secret_value()
            if secret.startswith("change-me") or len(secret) < 32:
                raise ValueError("AUTH_JWT_SECRET must be set to a strong secret in production")
        return self

    @property
    def async_database_url(self) -> str:
        """Return a SQLAlchemy async URL using asyncpg.

        Development URLs may come with another PostgreSQL driver (for example
        ``postgresql+psycopg://``); the application always runs on asyncpg.
        """
        parts = urlsplit(self.database_url)
        scheme = parts.scheme
        if scheme in {"postgres", "postgresql", "postgresql+psycopg"}:
            scheme = "postgresql+asyncpg"
        elif scheme == "postgresql+asyncpg":
            scheme = "postgresql+asyncpg"
        else:
            raise ValueError(f"Unsupported database URL scheme: {scheme}")
        return urlunsplit(parts._replace(scheme=scheme))

    @property
    def psycopg_database_url(self) -> str:
        """Connection URL for psycopg (LangGraph PostgreSQL checkpointer)."""
        parts = urlsplit(self.async_database_url)
        return urlunsplit(parts._replace(scheme="postgresql"))

    @property
    def llm_mode(self) -> str:
        return "live" if self.llm_api_key.get_secret_value().strip() else "demo"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
