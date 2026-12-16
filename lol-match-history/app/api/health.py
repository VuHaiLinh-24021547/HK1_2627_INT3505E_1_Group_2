"""Public liveness/readiness health endpoint checking Database and Redis."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import current_app, jsonify
from sqlalchemy import text

from ..extensions import db, get_redis
from . import api_v1, api_v2
from .versioning import SUPPORTED_API_VERSIONS, is_v2_request


@api_v1.get("/health")
@api_v2.get("/health")
def get_health():
    db_status = "up"
    try:
        db.session.execute(text("SELECT 1"))
    except Exception:
        db_status = "down"

    redis_status = "up"
    try:
        if not get_redis().ping():
            redis_status = "down"
    except Exception:
        redis_status = "down"

    ok = db_status == "up" and redis_status == "up"
    v2 = is_v2_request()
    body = {
        "status": "ok" if ok else "degraded",
        "database": db_status,
        "redis": redis_status,
        "version": (
            current_app.config.get("API_V2_VERSION", "2.0.0")
            if v2
            else current_app.config.get("API_VERSION", "1.0.0")
        ),
        "syncMode": current_app.config.get("SYNC_MODE", "thread"),
        "riotApiKeyConfigured": bool(current_app.config.get("RIOT_API_KEY")),
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    if v2:
        body["apiVersion"] = "v2"
        body["supportedVersions"] = list(SUPPORTED_API_VERSIONS)
    return jsonify(body), (200 if ok else 503)
