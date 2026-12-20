"""PostgreSQL-backed LangGraph checkpointer lifecycle."""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, cast

from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings


@dataclass
class CheckpointerHandle:
    pool: AsyncConnectionPool
    saver: BaseCheckpointSaver[Any]

    async def close(self) -> None:
        await self.pool.close()


class PooledAsyncPostgresSaver(BaseCheckpointSaver[Any]):
    """Shard one AsyncPostgresSaver per pooled connection.

    ``AsyncPostgresSaver`` guards its connection pool with a single asyncio
    lock, which serializes every checkpoint read/write of the process. Several
    savers sharing the pool each keep their own lock, so concurrent graph runs
    use the pool in parallel.
    """

    def __init__(self, savers: Sequence[AsyncPostgresSaver]) -> None:
        if not savers:
            raise ValueError("At least one checkpointer saver is required")
        super().__init__(serde=savers[0].serde)
        self._savers = list(savers)
        self._counter = itertools.count()
        self._resumable_threads: set[str] = set()

    def _pick(self) -> AsyncPostgresSaver:
        return self._savers[next(self._counter) % len(self._savers)]

    async def aget_tuple(self, config: Any) -> CheckpointTuple | None:
        return await self._pick().aget_tuple(config)

    async def alist(
        self,
        config: Any,
        *,
        filter: dict[str, Any] | None = None,
        before: Any = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        saver = self._pick()
        async for item in saver.alist(
            config, filter=filter, before=before, limit=limit
        ):
            yield item

    async def aput(
        self,
        config: Any,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> Any:
        configurable = config["configurable"]
        thread_id = str(configurable["thread_id"])
        channel_values = checkpoint.get("channel_values") or {}
        # Only an interrupted human-approval run can be resumed later. Terminal
        # runs are already persisted in agent_runs/conversation_messages and
        # their audit trail, so skipping their checkpoints saves two WAL
        # commits per request.
        resumable = any(
            str(key) == "branch:to:human_approval" for key in channel_values
        )
        if resumable:
            self._resumable_threads.add(thread_id)
            return await self._pick().aput(config, checkpoint, metadata, new_versions)
        self._resumable_threads.discard(thread_id)
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": str(configurable.get("checkpoint_ns", "")),
                "checkpoint_id": str(checkpoint["id"]),
            }
        }

    async def aput_writes(
        self,
        config: Any,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = str(config["configurable"]["thread_id"])
        if thread_id not in self._resumable_threads:
            return
        await self._pick().aput_writes(config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.gather(
            *(saver.adelete_thread(thread_id) for saver in self._savers)
        )


async def create_checkpointer(settings: Settings) -> CheckpointerHandle:
    """Open a bounded psycopg pool; tables are created by Alembic 0002."""
    pool_size = max(1, settings.agent_checkpoint_pool_size)
    pool = AsyncConnectionPool(
        conninfo=settings.psycopg_database_url,
        min_size=1,
        max_size=pool_size,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await pool.open(wait=False)
    savers = [AsyncPostgresSaver(cast(Any, pool)) for _ in range(pool_size)]
    saver: BaseCheckpointSaver[Any] = PooledAsyncPostgresSaver(savers)
    return CheckpointerHandle(pool=pool, saver=saver)
