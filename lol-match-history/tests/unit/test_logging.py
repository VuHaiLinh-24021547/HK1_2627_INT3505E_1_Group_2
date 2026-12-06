"""Unit tests for basic request logging and TraceIdFilter."""
from __future__ import annotations

import logging

from app import create_app


def test_request_logging_emits_status_duration_and_trace_id_without_leaking_token(client, auth_headers, caplog):
    headers = auth_headers(["matches:read"])
    bearer_token = headers["Authorization"].split(" ", 1)[1]

    with caplog.at_level(logging.INFO, logger="app.http"):
        resp = client.get("/api/v1/health", headers=headers)

    assert resp.status_code == 200
    trace_id = resp.headers["X-Trace-Id"]
    http_records = [r for r in caplog.records if r.name == "app.http"]
    assert len(http_records) == 1

    rec = http_records[0]
    msg = rec.getMessage()
    assert "GET /api/v1/health -> 200" in msg
    assert "ms)" in msg
    assert bearer_token not in msg
    assert getattr(rec, "trace_id", None) == trace_id


def test_configure_logging_does_not_duplicate_handlers():
    create_app("test")
    create_app("test")
    app_logger = logging.getLogger("app")
    tagged = [h for h in app_logger.handlers if getattr(h, "_riftreview_stream_handler", False)]
    assert len(tagged) == 1
