"""ASGI middleware: trace correlation, structured access logs and HTTP metrics."""

from __future__ import annotations

import hashlib
import logging
import time
import uuid

from opentelemetry.propagators.textmap import TextMapPropagator
from opentelemetry.trace import SpanKind, Status, StatusCode, Tracer
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import set_trace_context
from app.core.metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL

logger = logging.getLogger("guichet.access")


class ObservabilityMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        tracer: Tracer,
        metrics_enabled: bool = True,
    ) -> None:
        self.app = app
        self.tracer = tracer
        self.metrics_enabled = metrics_enabled
        self.propagator: TextMapPropagator = TraceContextTextMapPropagator()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET"))
        path = str(scope.get("path", "/"))
        raw_headers = scope.get("headers", [])
        carrier = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in raw_headers
        }
        parent_context = self.propagator.extract(carrier=carrier)
        request_id = carrier.get("x-request-id") or uuid.uuid4().hex
        status_code = 500
        started = time.perf_counter()
        span_name = f"{method} {path}"

        with self.tracer.start_as_current_span(
            span_name,
            context=parent_context,
            kind=SpanKind.SERVER,
        ) as span:
            span_context = span.get_span_context()
            trace_id = format(span_context.trace_id, "032x")
            span_id = format(span_context.span_id, "016x")
            set_trace_context(trace_id=trace_id, span_id=span_id, request_id=request_id)

            async def send_wrapper(message: Message) -> None:
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = int(message["status"])
                    headers = MutableHeaders(scope=message)
                    headers.append("x-request-id", request_id)
                    headers.append("x-trace-id", trace_id)
                await send(message)

            error: BaseException | None = None
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:
                error = exc
                status_code = 500
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR))
                raise
            finally:
                duration = time.perf_counter() - started
                route_object = scope.get("route")
                route = getattr(route_object, "path", None)
                if route is None:
                    route = path if status_code != 404 else "unmatched"
                span.update_name(f"{method} {route}")
                span.set_attribute("http.route", route)
                span.set_attribute("http.status_code", status_code)
                if status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                state = scope.get("state") or {}
                employee_id = state.get("employee_id")
                employee_pseudo = (
                    hashlib.sha256(str(employee_id).encode("utf-8")).hexdigest()[:12]
                    if employee_id
                    else None
                )
                extra = {
                    "http_method": method,
                    "route": route,
                    "status": status_code,
                    "latency_ms": round(duration * 1000, 2),
                    "request_id": request_id,
                    "employee_pseudo": employee_pseudo,
                }
                if error is not None:
                    logger.error(
                        "http_request",
                        extra=extra,
                        exc_info=(type(error), error, error.__traceback__),
                    )
                else:
                    logger.info("http_request", extra=extra)
                if self.metrics_enabled:
                    HTTP_REQUESTS_TOTAL.labels(
                        method=method, route=route, status=str(status_code)
                    ).inc()
                    HTTP_REQUEST_DURATION_SECONDS.labels(
                        method=method, route=route
                    ).observe(duration)
                set_trace_context(trace_id=None, span_id=None, request_id=None)
