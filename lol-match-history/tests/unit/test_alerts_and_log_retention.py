"""Tests for Prometheus alert rules, security event metrics (DDoS/injection), and 7-day auto log pruning."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from app.extensions import db
from app.models import AppLog

ROOT_DIR = Path(__file__).resolve().parents[2]


def test_prometheus_config_and_alert_rules_are_valid_yaml():
    prom = yaml.safe_load((ROOT_DIR / "prometheus.yml").read_text(encoding="utf-8"))
    assert "prometheus_alerts.yml" in prom["rule_files"]

    alerts = yaml.safe_load((ROOT_DIR / "prometheus_alerts.yml").read_text(encoding="utf-8"))
    rules = alerts["groups"][0]["rules"]
    names = {r["alert"] for r in rules}
    assert "PotentialDDoSOrRateLimitFlood" in names
    assert "CodeInjectionAttemptDetected" in names
    assert "HighHttp5xxErrorRate" in names
    assert "HighApiLatencyP95" in names


def test_security_events_counter_tracks_rate_limit_and_injection_attempts(app, client, seeded_db):
    app.config["RATE_LIMIT_ENABLED"] = True
    app.config["RATE_LIMIT_OAUTH_MAX"] = 1

    # 1. Trigger SQLi & XSS injection detection
    client.get(f"/api/v1/players/{seeded_db}/matches?cursor=1' OR 1=1--")
    client.get("/api/v1/health?x=<script>alert(1)</script>")

    # 2. Trigger rate_limit (2nd call to /oauth/tokens -> 429)
    payload = {"grant_type": "client_credentials", "client_id": "demo-client", "client_secret": "demo-secret"}
    assert client.post("/api/v1/oauth/tokens", json=payload).status_code == 200
    assert client.post("/api/v1/oauth/tokens", json=payload).status_code == 429

    metrics_text = client.get("/metrics").get_data(as_text=True)
    assert 'riftreview_security_events_total{event_type="injection_attempt",vector="sqli"} 1.0' in metrics_text
    assert 'riftreview_security_events_total{event_type="injection_attempt",vector="xss"} 1.0' in metrics_text
    assert 'riftreview_security_events_total{event_type="rate_limit",vector="oauth"} 1.0' in metrics_text


def test_default_7_day_auto_log_pruning_and_throttle(app, client):
    assert app.config["LOG_RETENTION_DAYS"] == 7

    now = datetime.now(timezone.utc)
    with app.app_context():
        db.session.add(
            AppLog(
                created_at=now - timedelta(days=8),
                level="INFO",
                logger_name="app.http",
                message="expired-over-1-week",
            )
        )
        db.session.add(
            AppLog(
                created_at=now - timedelta(days=3),
                level="WARNING",
                logger_name="app.http",
                message="recent-within-1-week",
            )
        )
        db.session.commit()

    app.config["LOG_AUTO_PRUNE_ENABLED"] = True
    app.config["LOG_PRUNE_INTERVAL_SEC"] = 3600

    # First request triggers auto-prune and deletes the 8-day-old row
    assert client.get("/api/v1/health").status_code == 200

    with app.app_context():
        rows = db.session.query(AppLog).all()
        assert len(rows) == 1
        assert rows[0].message == "recent-within-1-week"

        # Insert another expired row; second request within interval must be throttled by Redis lock
        db.session.add(
            AppLog(
                created_at=now - timedelta(days=10),
                level="INFO",
                logger_name="app.http",
                message="second-expired-throttled",
            )
        )
        db.session.commit()

    assert client.get("/api/v1/health").status_code == 200
    with app.app_context():
        assert db.session.query(AppLog).count() == 2
