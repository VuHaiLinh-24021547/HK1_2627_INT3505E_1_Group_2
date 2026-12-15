"""Tests for security hardening: rate limiting, security headers, safe ML model, log pruning, prod guards."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cli import seed_demo_data
from app.config import validate_config
from app.extensions import db
from app.ml.model import load_win_model, train_win_probability_model
from app.models import AppLog


def test_rate_limiting_on_oauth_and_api_endpoints(app, client, auth_headers, seeded_db):
    app.config["RATE_LIMIT_ENABLED"] = True
    app.config["RATE_LIMIT_WINDOW_SEC"] = 60
    app.config["RATE_LIMIT_OAUTH_MAX"] = 2
    app.config["RATE_LIMIT_API_MAX"] = 2

    # 1. OAuth endpoint allows 2 requests, blocks the 3rd with 429 RFC 9457
    payload = {"grant_type": "client_credentials", "client_id": "demo-client", "client_secret": "demo-secret"}
    r1 = client.post("/api/v1/oauth/tokens", json=payload)
    r2 = client.post("/api/v1/oauth/tokens", json=payload)
    r3 = client.post("/api/v1/oauth/tokens", json=payload)
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Limit"] == "2"
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"
    assert r3.status_code == 429
    assert r3.mimetype == "application/problem+json"
    assert r3.get_json()["code"] == "RATE_LIMIT_EXCEEDED"
    assert int(r3.headers["Retry-After"]) >= 1

    # 2. General API endpoint has separate bucket (allows 2, blocks 3rd)
    headers = auth_headers(["matches:read"])
    a1 = client.get(f"/api/v1/players/{seeded_db}/matches", headers=headers)
    a2 = client.get(f"/api/v1/players/{seeded_db}/matches", headers=headers)
    a3 = client.get(f"/api/v1/players/{seeded_db}/matches", headers=headers)
    assert a1.status_code == 200
    assert a2.status_code == 200
    assert a3.status_code == 429
    assert a3.get_json()["code"] == "RATE_LIMIT_EXCEEDED"

    # 3. /api/v1/health is exempt from rate limiting
    for _ in range(4):
        assert client.get("/api/v1/health").status_code == 200


def test_http_security_headers_attached(client):
    r_api = client.get("/api/v1/health")
    assert r_api.status_code == 200
    assert r_api.headers["X-Content-Type-Options"] == "nosniff"
    assert r_api.headers["X-Frame-Options"] == "DENY"
    assert r_api.headers["Referrer-Policy"] == "no-referrer"
    assert "geolocation=()" in r_api.headers["Permissions-Policy"]
    assert "default-src 'none'" in r_api.headers["Content-Security-Policy"]

    # Swagger UI should NOT receive the restrictive default-src 'none' CSP
    r_docs = client.get("/api/v1/docs/")
    assert r_docs.status_code == 200
    assert "Content-Security-Policy" not in r_docs.headers


def test_ml_model_uses_safe_json_hmac_and_rejects_tampered_file(app, tmp_path):
    model_file = tmp_path / "win_prob_model.pkl"
    with app.app_context():
        seed_demo_data()
        train_win_probability_model(output_path=model_file, min_matches=6)

        sig_file = tmp_path / "win_prob_model.pkl.sig"
        assert model_file.is_file()
        assert sig_file.is_file()
        # Verify stored artifact is plain UTF-8 JSON (not binary pickle)
        assert model_file.read_text(encoding="utf-8").lstrip().startswith("{")

        # First load populates cache; second load returns cached object
        b1 = load_win_model(model_file)
        b2 = load_win_model(model_file)
        assert b1 is not None
        assert b1 is b2

        # Tampering with model bytes invalidates HMAC signature and returns None
        model_file.write_bytes(model_file.read_bytes() + b" ")
        app.extensions.pop("ml_model_cache", None)
        assert load_win_model(model_file) is None


def test_prune_logs_cli_deletes_only_old_rows(app):
    now = datetime.now(timezone.utc)
    with app.app_context():
        db.session.add(
            AppLog(
                created_at=now - timedelta(days=45),
                level="INFO",
                logger_name="app.http",
                message="old-log",
            )
        )
        db.session.add(
            AppLog(
                created_at=now - timedelta(days=2),
                level="WARNING",
                logger_name="app.http",
                message="recent-log",
            )
        )
        db.session.commit()

    runner = app.test_cli_runner()
    res = runner.invoke(args=["prune-logs", "--days", "30"])
    assert res.exit_code == 0
    assert "Pruned 1 app_logs rows" in res.output

    with app.app_context():
        remaining = db.session.query(AppLog).all()
        assert len(remaining) == 1
        assert remaining[0].message == "recent-log"


def test_prod_config_rejects_enable_dev_oauth():
    with pytest.raises(RuntimeError, match="ENABLE_DEV_OAUTH"):
        validate_config(
            {
                "SECRET_KEY": "prod-strong-secret-key",
                "ENABLE_DEV_OAUTH": True,
                "JWT_JWKS_URL": "https://www.googleapis.com/oauth2/v3/certs",
            },
            "prod",
        )
