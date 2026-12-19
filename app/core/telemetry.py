"""OpenTelemetry tracing setup with optional OTLP export."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.core.config import Settings

_configured = False


def setup_telemetry(settings: Settings) -> trace.Tracer:
    """Configure the tracer provider once per process and return a tracer."""
    global _configured
    if not _configured:
        resource = Resource.create(
            {
                "service.name": settings.otel_service_name,
                "deployment.environment": settings.otel_resource_environment,
                "service.version": settings.app_version,
            }
        )
        provider = TracerProvider(resource=resource)
        if settings.otel_enabled:
            exporter = OTLPSpanExporter(
                endpoint=settings.otel_exporter_otlp_endpoint,
                insecure=settings.otel_exporter_otlp_insecure,
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _configured = True
    tracer = trace.get_tracer(settings.otel_service_name, settings.app_version)
    if settings.otel_enabled:
        SQLAlchemyInstrumentor().instrument(tracer_provider=trace.get_tracer_provider())
    return tracer
