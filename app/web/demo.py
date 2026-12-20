"""Public demo helpers: displayed demo accounts and admin reset-to-zero."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.service import record_audit_event
from app.core.config import Settings
from app.db.seed import seed_session

logger = logging.getLogger(__name__)

DEMO_RESET_TABLES = (
    "conversation_messages",
    "conversations",
    "tool_calls",
    "approval_requests",
    "agent_runs",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "payments",
    "tickets",
    "clients",
    "employees",
    "agencies",
    "audit_events",
    "audit_chain_heads",
    "audit_chain_anchors",
)
REDIS_CLEANUP_PATTERNS = (
    "guichet:rag:answer:*",
    "guichet:idem:*",
    "guichet:llm:quota:*",
)


def demo_accounts(settings: Settings) -> list[dict[str, str]]:
    """Demo credentials shown on the public login page (fictitious accounts)."""
    return [
        {
            "role": "agent",
            "label": "Agent service client",
            "email": settings.seed_agent_email,
            "password": settings.seed_agent_password.get_secret_value(),
        },
        {
            "role": "superviseur",
            "label": "Superviseur",
            "email": settings.seed_supervisor_email,
            "password": settings.seed_supervisor_password.get_secret_value(),
        },
        {
            "role": "admin",
            "label": "Administrateur",
            "email": settings.seed_admin_email,
            "password": settings.seed_admin_password.get_secret_value(),
        },
    ]


async def reset_demo_data(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis | None,
    *,
    actor_id: str,
) -> dict[str, Any]:
    """Reset all demo business data to the seed state and keep an audit trace."""
    async with session_factory() as session:
        async with session.begin():
            table_list = ", ".join(DEMO_RESET_TABLES)
            await session.execute(text(f"TRUNCATE TABLE {table_list} CASCADE"))
            await session.execute(
                text("SELECT setval('ticket_number_seq', 51, false)")
            )
            await session.execute(
                text("SELECT setval('payment_number_seq', 120, false)")
            )
            await session.execute(
                text(
                    "INSERT INTO audit_chain_heads (chain_id, prev_hash) "
                    "SELECT value, repeat('0', 64) FROM generate_series(0, 4095) AS value"
                )
            )
            counts = await seed_session(session, settings)
            trace_id = uuid.uuid4().hex
            await record_audit_event(
                session,
                actor=actor_id,
                action="demo.reset",
                subject_type="demo",
                subject_id="reset",
                payload={"seeded": counts},
                trace_id=trace_id,
            )
    cleared = 0
    if redis is not None:
        try:
            for pattern in REDIS_CLEANUP_PATTERNS:
                keys = [key async for key in redis.scan_iter(match=pattern)]
                if keys:
                    cleared += int(await redis.delete(*keys))
        except Exception as exc:
            logger.warning(
                "demo_reset_redis_cleanup_failed",
                extra={"error_type": type(exc).__name__},
            )
    logger.info("demo_reset_completed", extra={"seeded": counts, "cache_cleared": cleared})
    return {"seeded": counts, "cache_cleared": cleared}
