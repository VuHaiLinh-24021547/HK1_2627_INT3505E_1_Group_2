"""Prometheus RED metrics (Rate, Errors, Duration) powered by prometheus-flask-exporter."""
from __future__ import annotations

from flask import Flask, current_app, has_app_context, request
from prometheus_client import CollectorRegistry, Counter
from prometheus_flask_exporter import PrometheusMetrics

_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


def record_security_event(event_type: str, vector: str = "generic") -> None:
    """Increment the Prometheus security events counter when metrics are enabled."""
    if not has_app_context():
        return
    counter = current_app.extensions.get("prometheus_security_counter")
    if counter is not None:
        counter.labels(event_type=event_type, vector=vector).inc()


def init_metrics(app: Flask) -> PrometheusMetrics | None:
    """Attach Prometheus RED metrics exporter (/metrics) to the Flask app."""
    if not app.config.get("METRICS_ENABLED", True):
        return None

    registry = CollectorRegistry()
    metrics = PrometheusMetrics(
        app,
        path="/metrics",
        group_by="url_rule",
        defaults_prefix="riftreview",
        buckets=_DURATION_BUCKETS,
        excluded_paths=["^/metrics$"],
        export_defaults=True,
        registry=registry,
    )
    metrics.info(
        "riftreview_app_info",
        "RiftReview LoL Match History API build information",
        version=str(app.config.get("API_VERSION", "1.0.0")),
    )

    error_counter = Counter(
        "riftreview_http_errors_total",
        "Total HTTP error responses (4xx and 5xx) grouped by route template",
        labelnames=("method", "url_rule", "status", "error_class"),
        registry=registry,
    )

    security_counter = Counter(
        "riftreview_security_events_total",
        "Total detected security events (rate_limit, injection_attempt)",
        labelnames=("event_type", "vector"),
        registry=registry,
    )

    @app.after_request
    def _record_error_metric(response):
        if request.path != "/metrics" and response.status_code >= 400:
            route_path = request.url_rule.rule if request.url_rule is not None else "unmatched"
            error_class = "5xx" if response.status_code >= 500 else "4xx"
            error_counter.labels(
                method=request.method,
                url_rule=route_path,
                status=str(response.status_code),
                error_class=error_class,
            ).inc()
        return response

    app.extensions["prometheus_metrics"] = metrics
    app.extensions["prometheus_registry"] = registry
    app.extensions["prometheus_security_counter"] = security_counter
    return metrics
