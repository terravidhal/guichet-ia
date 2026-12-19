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
