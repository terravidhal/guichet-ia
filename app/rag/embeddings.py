"""Local multilingual embeddings with fastembed (no remote API at runtime)."""

from __future__ import annotations

import asyncio
import threading
import warnings
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol, cast

from app.core.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Embedder(Protocol):
    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class LocalEmbedder:
    """Lazy, thread-safe wrapper around a fastembed ONNX model.

    The model is loaded once per process from ``EMBEDDING_CACHE_DIR``. In
    development it may be downloaded on first use; in production the cache is
    pre-populated and mounted read-only (``EMBEDDING_LOCAL_FILES_ONLY=true``).
    Encoding runs in a worker thread so the asyncio event loop stays responsive.
    """

    def __init__(self, settings: Settings) -> None:
        self._model_name = settings.embedding_model
        cache_dir = Path(settings.embedding_cache_dir)
        if not cache_dir.is_absolute():
            cache_dir = PROJECT_ROOT / cache_dir
        self._cache_dir = cache_dir
        self._local_files_only = settings.embedding_local_files_only
        self._threads = settings.embedding_threads
        self._dimensions = settings.embedding_dimensions
        self._model: object | None = None
        self._model_lock = threading.Lock()
        self._encode_lock = threading.Lock()
        # One dedicated worker thread per process: queued queries wait in the
        # event loop instead of occupying the shared asyncio thread pool.
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="fastembed"
        )

    def _get_model(self) -> object:
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    from fastembed import TextEmbedding

                    with warnings.catch_warnings():
                        warnings.filterwarnings(
                            "ignore",
                            message=".*now uses mean pooling.*",
                        )
                        self._model = TextEmbedding(
                            model_name=self._model_name,
                            cache_dir=str(self._cache_dir),
                            local_files_only=self._local_files_only,
                            threads=self._threads if self._threads > 0 else None,
                        )
        return self._model

    async def warmup(self) -> None:
        """Load the ONNX model before readiness so the first query stays fast."""
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._get_model)

    def _encode_sync(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = cast(Any, self._get_model())
        with self._encode_lock:
            raw_vectors = cast(Iterable[Iterable[float]], model.embed(texts))
            vectors: list[list[float]] = []
            for raw in raw_vectors:
                vector = [float(value) for value in raw]
                if len(vector) != self._dimensions:
                    raise ValueError(
                        f"Embedding dimension {len(vector)} != {self._dimensions}"
                    )
                vectors.append(vector)
        return vectors

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._encode_sync, list(texts))

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self.embed_documents([text])
        if len(vectors) != 1:
            raise ValueError("Embedding backend returned an unexpected number of vectors")
        return vectors[0]
