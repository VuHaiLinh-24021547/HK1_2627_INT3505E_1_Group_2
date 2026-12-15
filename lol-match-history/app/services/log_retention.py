"""Automatic and CLI-driven retention pruning for the `app_logs` table (default: 7 days)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from flask import current_app, has_app_context
from sqlalchemy import delete

from ..extensions import db, get_redis
from ..models import AppLog

log = logging.getLogger("app.services.log_retention")

AUTO_PRUNE_LOCK_KEY = "logs:auto_prune:lock"


def prune_old_logs(retention_days: int | None = None) -> int:
    """Delete rows from `app_logs` older than `retention_days` using an isolated connection."""
    days = retention_days if retention_days is not None else int(current_app.config.get("LOG_RETENTION_DAYS", 7))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with db.engine.begin() as conn:
        result = conn.execute(delete(AppLog.__table__).where(AppLog.__table__.c.created_at < cutoff))
        return int(result.rowcount or 0)


def maybe_auto_prune_logs() -> int:
    """Periodically prune expired `app_logs` rows (throttled via Redis SET NX EX)."""
    if not has_app_context():
        return 0
    cfg = current_app.config
    if not cfg.get("LOG_AUTO_PRUNE_ENABLED", False):
        return 0

    interval_sec = max(1, int(cfg.get("LOG_PRUNE_INTERVAL_SEC", 3600)))
    try:
        acquired = get_redis().set(AUTO_PRUNE_LOCK_KEY, "1", nx=True, ex=interval_sec)
        if not acquired:
            return 0
        deleted = prune_old_logs()
        if deleted > 0:
            log.info("Auto-pruned %d app_logs row(s) older than %d day(s).", deleted, int(cfg.get("LOG_RETENTION_DAYS", 7)))
        return deleted
    except Exception:
        # Never let background log cleanup break an API request.
        return 0
