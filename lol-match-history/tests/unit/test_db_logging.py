from __future__ import annotations

import logging

from sqlalchemy import select

from app.extensions import db
from app.logging_config import configure_logging
from app.models import AppLog, Player


def test_http_requests_persist_logs_to_database(app, client, auth_headers, seeded_db):
    app.config["LOG_TO_DB"] = True
    app.config["LOG_DB_LEVEL"] = "INFO"
    configure_logging(app)

    # 1. Public 200 request
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    health_trace = r_health.headers["X-Trace-Id"]

    # 2. Authenticated 200 request (captures subject)
    r_matches = client.get(
        f"/api/v1/players/{seeded_db}/matches",
        headers=auth_headers(["matches:read"], sub="demo-client"),
    )
    assert r_matches.status_code == 200
    matches_trace = r_matches.headers["X-Trace-Id"]

    # 3. Unauthenticated 401 request (logged at WARNING)
    r_unauth = client.get(f"/api/v1/players/{seeded_db}/matches")
    assert r_unauth.status_code == 401
    unauth_trace = r_unauth.headers["X-Trace-Id"]

    with app.app_context():
        logs = db.session.execute(select(AppLog).order_by(AppLog.id.asc())).scalars().all()
        by_trace = {row.trace_id: row for row in logs if row.logger_name == "app.http"}

        assert health_trace in by_trace
        h_log = by_trace[health_trace]
        assert h_log.level == "INFO"
        assert h_log.method == "GET"
        assert h_log.path == "/api/v1/health"
        assert h_log.status_code == 200
        assert h_log.duration_ms is not None and h_log.duration_ms >= 0
        assert h_log.subject is None

        assert matches_trace in by_trace
        m_log = by_trace[matches_trace]
        assert m_log.level == "INFO"
        assert m_log.status_code == 200
        assert m_log.subject == "demo-client"

        assert unauth_trace in by_trace
        u_log = by_trace[unauth_trace]
        assert u_log.level == "WARNING"
        assert u_log.status_code == 401


def test_db_logging_respects_log_db_level_and_captures_exceptions(app):
    app.config["LOG_TO_DB"] = True
    app.config["LOG_DB_LEVEL"] = "WARNING"
    configure_logging(app)

    logger = logging.getLogger("app.test_db")
    with app.app_context():
        logger.info("should-not-be-saved")
        try:
            raise ValueError("boom-for-db-log")
        except ValueError:
            logger.exception("something failed")

        rows = db.session.execute(select(AppLog).where(AppLog.logger_name == "app.test_db")).scalars().all()
        assert len(rows) == 1
        assert rows[0].level == "ERROR"
        assert rows[0].message == "something failed"
        assert rows[0].exc_text is not None
        assert "ValueError: boom-for-db-log" in rows[0].exc_text


def test_db_logging_uses_isolated_connection_and_does_not_commit_outer_session(app):
    app.config["LOG_TO_DB"] = True
    app.config["LOG_DB_LEVEL"] = "INFO"
    configure_logging(app)

    logger = logging.getLogger("app.tx_check")
    with app.app_context():
        db.session.add(
            Player(
                puuid="temp-uncommitted-puuid",
                region="vn2",
                game_name="Temp",
                tag_line="VN2",
            )
        )
        logger.warning("log-mid-transaction")
        db.session.rollback()

        assert db.session.get(Player, "temp-uncommitted-puuid") is None
        rows = db.session.execute(select(AppLog).where(AppLog.logger_name == "app.tx_check")).scalars().all()
        assert len(rows) == 1
        assert rows[0].message == "log-mid-transaction"


def test_db_logging_failure_never_breaks_request(app, client):
    app.config["LOG_TO_DB"] = True
    app.config["LOG_DB_LEVEL"] = "INFO"
    configure_logging(app)

    with app.app_context():
        AppLog.__table__.drop(db.engine)

    # Even with app_logs table missing, /health must still succeed cleanly
    r = client.get("/api/v1/health")
    assert r.status_code == 200
