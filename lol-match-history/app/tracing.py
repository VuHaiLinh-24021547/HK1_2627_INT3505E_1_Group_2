"""OpenTelemetry Flask instrumentation for distributed tracing and X-Trace-Id correlation."""
from __future__ import annotations

from flask import Flask
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)


def active_otel_trace_id() -> str | None:
    """Return the active OpenTelemetry span's 32-char hex trace ID, or None if no valid span."""
    span = trace.get_current_span()
    if span is None:
        return None
    ctx = span.get_span_context()
    if ctx is not None and ctx.is_valid:
        return format(ctx.trace_id, "032x")
    return None


def init_tracing(app: Flask, *, span_exporter: SpanExporter | None = None) -> TracerProvider | None:
    """Instrument the Flask app with OpenTelemetry FlaskInstrumentor."""
    if not app.config.get("OTEL_ENABLED", True):
        return None

    resource = Resource.create(
        {
            "service.name": str(app.config.get("OTEL_SERVICE_NAME", "riftreview-api")),
            "service.version": str(app.config.get("API_VERSION", "1.0.0")),
        }
    )
    provider = TracerProvider(resource=resource)

    if span_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    else:
        otlp_endpoint = str(app.config.get("OTEL_EXPORTER_OTLP_ENDPOINT") or "").strip()
        if otlp_endpoint:
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))
        if app.config.get("OTEL_CONSOLE_EXPORT", False):
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    FlaskInstrumentor().instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="/metrics",
    )
    app.extensions["otel_tracer_provider"] = provider
    return provider
