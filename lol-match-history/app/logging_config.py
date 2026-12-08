"""Structured logging setup with per-request trace_id correlation and database sink."""
from __future__ import annotations

import logging
import threading
import traceback
from datetime import datetime, timezone

from flask import Flask, current_app, g, has_app_context, has_request_context, request
from sqlalchemy import insert

_DB_HANDLER_TAG = "_riftreview_db_handler"
_LOCAL = threading.local()


class TraceIdFilter(logging.Filter):
    """Attach the active Flask request's trace_id (or '-') to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if has_request_context():
            record.trace_id = getattr(g, "trace_id", "-") or "-"
        else:
            record.trace_id = "-"
        return True


class DatabaseLogHandler(logging.Handler):
    """Persist application log records into `app_logs` using an isolated SQLAlchemy connection."""

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(_LOCAL, "in_emit", False) or not has_app_context():
            return
        if not current_app.config.get("LOG_TO_DB", False):
            return

        _LOCAL.in_emit = True
        try:
            from .extensions import db
            from .models import AppLog

            trace_id = getattr(record, "trace_id", None)
            method = getattr(record, "method", None)
            path = getattr(record, "path", None)
            subject = getattr(record, "subject", None)

            if has_request_context():
                if not trace_id or trace_id == "-":
                    trace_id = getattr(g, "trace_id", None)
                method = method or request.method
                path = path or request.path
                if subject is None:
                    auth = getattr(g, "auth", None)
                    if isinstance(auth, dict):
                        subject = auth.get("sub")

            if trace_id == "-":
                trace_id = None

            exc_text: str | None = None
            if record.exc_info:
                exc_text = "".join(traceback.format_exception(*record.exc_info)).strip()
            elif record.exc_text:
                exc_text = record.exc_text

            row = {
                "created_at": datetime.fromtimestamp(record.created, tz=timezone.utc),
                "level": str(record.levelname)[:16],
                "logger_name": str(record.name)[:128],
                "trace_id": str(trace_id)[:64] if trace_id else None,
                "method": str(method)[:16] if method else None,
                "path": str(path)[:255] if path else None,
                "status_code": getattr(record, "status_code", None),
                "duration_ms": getattr(record, "duration_ms", None),
                "subject": str(subject)[:128] if subject else None,
                "message": record.getMessage(),
                "exc_text": exc_text,
            }

            with db.engine.begin() as conn:
                conn.execute(insert(AppLog.__table__).values(**row))
        except Exception:
            # Never allow DB logging errors (e.g., DB offline or unmigrated table) to break requests.
            pass
        finally:
            _LOCAL.in_emit = False


def configure_logging(app: Flask) -> None:
    """Configure the 'app' logger hierarchy once without duplicating handlers."""
    level_name = str(app.config.get("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)

    db_level_name = str(app.config.get("LOG_DB_LEVEL", level_name)).upper()
    db_level = getattr(logging, db_level_name, logging.INFO)

    app_logger = logging.getLogger("app")
    app_logger.setLevel(min(level, db_level))

    has_db = any(getattr(h, _DB_HANDLER_TAG, False) for h in app_logger.handlers)
    if not has_db:
        db_handler = DatabaseLogHandler()
        db_handler.addFilter(TraceIdFilter())
        setattr(db_handler, _DB_HANDLER_TAG, True)
        app_logger.addHandler(db_handler)

    for h in app_logger.handlers:
        if getattr(h, _DB_HANDLER_TAG, False):
            h.setLevel(db_level)
