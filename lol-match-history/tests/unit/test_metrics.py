"""Unit/integration tests for Prometheus RED metrics (/metrics) via prometheus-flask-exporter."""
from __future__ import annotations

from app import create_app


def test_prometheus_metrics_exposes_red_metrics_grouped_by_url_rule(client, seeded_db):
    # 1. Successful request (Rate + Duration)
    r_ok = client.get("/api/v1/health")
    assert r_ok.status_code == 200

    # 2. Client error 401 on parameterized route (Errors + low-cardinality url_rule grouping)
    r_401 = client.get(f"/api/v1/players/{seeded_db}/matches")
    assert r_401.status_code == 401

    # 3. Scrape /metrics
    r_metrics = client.get("/metrics")
    assert r_metrics.status_code == 200
    body = r_metrics.get_data(as_text=True)

    # Static app info
    assert "riftreview_app_info" in body

    # Rate & Duration (histogram buckets, count, sum)
    assert "riftreview_http_request_duration_seconds_bucket" in body
    assert "riftreview_http_request_duration_seconds_count" in body
    assert "riftreview_http_request_duration_seconds_sum" in body
    assert 'url_rule="/api/v1/health"' in body

    # Grouped by url_rule template, NOT raw PUUID (prevents high-cardinality explosion)
    assert 'url_rule="/api/v1/players/<puuid>/matches"' in body
    assert seeded_db not in body

    # Errors counter (4xx/5xx)
    assert (
        'riftreview_http_errors_total{error_class="4xx",method="GET",'
        'status="401",url_rule="/api/v1/players/<puuid>/matches"} 1.0'
    ) in body


def test_multiple_app_factory_instances_do_not_collide_in_registry():
    app1 = create_app("test")
    app2 = create_app("test")
    assert app1.extensions["prometheus_registry"] is not app2.extensions["prometheus_registry"]
    assert app1.test_client().get("/metrics").status_code == 200
    assert app2.test_client().get("/metrics").status_code == 200
