"""Token accounting helpers for audit events (deterministic estimate in demo mode)."""

from __future__ import annotations

import math
from typing import Any


def estimate_tokens(text: str) -> int:
    """Deterministic rough token estimate (about four characters per token)."""
    if not text.strip():
        return 0
    return max(1, math.ceil(len(text) / 4))


def usage_from_response(response: Any) -> tuple[int, int]:
    """Extract (input_tokens, output_tokens) from a LangChain AIMessage if present."""
    usage = getattr(response, "usage_metadata", None)
    if isinstance(usage, dict):
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        if input_tokens or output_tokens:
            return input_tokens, output_tokens
    metadata = getattr(response, "response_metadata", None)
    if isinstance(metadata, dict):
        token_usage = metadata.get("token_usage")
        if isinstance(token_usage, dict):
            return (
                int(token_usage.get("prompt_tokens") or 0),
                int(token_usage.get("completion_tokens") or 0),
            )
    return 0, 0
