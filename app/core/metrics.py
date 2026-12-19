"""Prometheus metrics exposed on the internal /metrics endpoint."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "guichet_http_requests_total",
    "Total HTTP requests handled by the API.",
    ["method", "route", "status"],
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "guichet_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "route"],
)
RATE_LIMIT_DECISIONS_TOTAL = Counter(
    "guichet_rate_limit_decisions_total",
    "Rate limit decisions by outcome.",
    ["outcome"],
)
RAG_QUERIES_TOTAL = Counter(
    "guichet_rag_queries_total",
    "RAG queries by outcome and cache status.",
    ["outcome", "cache"],
)
RAG_RETRIEVAL_DURATION_SECONDS = Histogram(
    "guichet_rag_retrieval_duration_seconds",
    "Hybrid retrieval latency in seconds.",
)
RAG_GENERATION_DURATION_SECONDS = Histogram(
    "guichet_rag_generation_duration_seconds",
    "Grounded answer generation latency in seconds.",
    ["llm_mode"],
)
RAG_CHUNKS_INDEXED_TOTAL = Counter(
    "guichet_rag_chunks_indexed_total",
    "Corpus chunks embedded and indexed.",
)
LLM_CALLS_TOTAL = Counter(
    "guichet_llm_calls_total",
    "LLM calls by mode and outcome.",
    ["mode", "outcome"],
)
LLM_CALL_DURATION_SECONDS = Histogram(
    "guichet_llm_call_duration_seconds",
    "LLM call latency in seconds.",
    ["mode"],
)
AGENT_RUNS_TOTAL = Counter(
    "guichet_agent_runs_total",
    "Agent graph runs by category and final status.",
    ["category", "status"],
)
AGENT_ROUTE_CONFIDENCE = Histogram(
    "guichet_agent_route_confidence",
    "Router confidence score distribution.",
    ["category"],
)
AGENT_TOOL_CALLS_TOTAL = Counter(
    "guichet_agent_tool_calls_total",
    "Tool calls by tool name and outcome.",
    ["tool", "status"],
)
AGENT_APPROVALS_TOTAL = Counter(
    "guichet_agent_approvals_total",
    "Human approval decisions by action and decision.",
    ["action", "decision"],
)
