"""PostgreSQL-backed LangGraph checkpointer lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings


@dataclass
class CheckpointerHandle:
    pool: AsyncConnectionPool
    saver: AsyncPostgresSaver

    async def close(self) -> None:
        await self.pool.close()


async def create_checkpointer(settings: Settings) -> CheckpointerHandle:
    """Open a bounded psycopg pool; tables are created by Alembic 0002."""
    pool = AsyncConnectionPool(
        conninfo=settings.psycopg_database_url,
        min_size=1,
        max_size=max(1, settings.agent_checkpoint_pool_size),
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await pool.open(wait=False)
    saver = AsyncPostgresSaver(cast(Any, pool))
    return CheckpointerHandle(pool=pool, saver=saver)
