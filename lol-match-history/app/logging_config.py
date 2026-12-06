"""Basic structured logging setup with per-request trace_id correlation."""
from __future__ import annotations

import logging
import sys

from flask import Flask, g, has_request_context

_HANDLER_TAG = "_riftreview_stream_handler"


class TraceIdFilter(logging.Filter):
    """Attach the active Flask request's trace_id (or '-') to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if has_request_context():
            record.trace_id = getattr(g, "trace_id", "-") or "-"
        else:
            record.trace_id = "-"
        return True


def configure_logging(app: Flask) -> None:
    """Configure the 'app' logger hierarchy once without duplicating handlers."""
    level_name = str(app.config.get("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)

    app_logger = logging.getLogger("app")
    app_logger.setLevel(level)

    has_handler = any(getattr(h, _HANDLER_TAG, False) for h in app_logger.handlers)
    if not has_handler:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s %(levelname)s [%(name)s] trace=%(trace_id)s %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
        )
        handler.addFilter(TraceIdFilter())
        setattr(handler, _HANDLER_TAG, True)
        app_logger.addHandler(handler)

    for h in app_logger.handlers:
        if getattr(h, _HANDLER_TAG, False):
            h.setLevel(level)
