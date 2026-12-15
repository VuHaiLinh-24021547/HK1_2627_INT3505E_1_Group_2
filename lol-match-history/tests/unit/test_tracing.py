"""Unit/integration tests for OpenTelemetry Flask tracing and X-Trace-Id correlation."""
from __future__ import annotations

from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


def test_flask_requests_create_otel_spans_and_correlate_x_trace_id(app, client):
    exporter = InMemorySpanExporter()
    provider = app.extensions["otel_tracer_provider"]
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    x_trace_id = resp.headers["X-Trace-Id"]

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    otel_trace_id = format(span.context.trace_id, "032x")
    assert x_trace_id == otel_trace_id
    assert span.resource.attributes["service.name"] == "riftreview-api"
    assert span.attributes.get("http.route") == "/api/v1/health"


def test_w3c_traceparent_propagates_to_span_and_x_trace_id(app, client):
    exporter = InMemorySpanExporter()
    provider = app.extensions["otel_tracer_provider"]
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    incoming_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_parent_span = "00f067aa0ba902b7"
    traceparent = f"00-{incoming_trace_id}-{incoming_parent_span}-01"

    resp = client.get("/api/v1/health", headers={"traceparent": traceparent})
    assert resp.status_code == 200
    assert resp.headers["X-Trace-Id"] == incoming_trace_id

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert format(spans[0].context.trace_id, "032x") == incoming_trace_id


def test_metrics_endpoint_is_excluded_from_tracing(app, client):
    exporter = InMemorySpanExporter()
    provider = app.extensions["otel_tracer_provider"]
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert len(exporter.get_finished_spans()) == 0
