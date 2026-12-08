"""Flask application factory for RiftReview LoL Match History & Analytics API."""
from __future__ import annotations

import logging
import os
import time
import uuid
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask, g, request

from .config import CONFIG_MAP, DevLiteConfig, validate_config
from .extensions import db, init_redis, migrate
from .logging_config import configure_logging

http_log = logging.getLogger("app.http")


def _generate_rsa_pair() -> tuple[str, str]:
    """Generate an ephemeral 2048-bit RSA keypair (PEM) for Dev/Test when keys are not configured."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    return priv, pub


def create_app(config_name: str | None = None) -> Flask:
    """Application factory: configure Flask app, extensions, blueprints, error handlers, and CLI."""
    app = Flask(__name__)

    # Load config from argument or APP_ENV (defaults to devlite)
    env_name = (config_name or os.getenv("APP_ENV") or "devlite").strip().lower()
    cfg_cls = CONFIG_MAP.get(env_name, DevLiteConfig)
    app.config.from_object(cfg_cls)
    validate_config(app.config, env_name)

    configure_logging(app)

    # Preserve JSON key order and allow UTF-8 characters without ASCII escaping
    app.json.sort_keys = False
    app.json.ensure_ascii = False

    # Ensure parent directory exists for file-backed SQLite databases
    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if uri.startswith("sqlite:///") and not uri.endswith(":memory:"):
        db_path = Path(uri.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    # Auto-generate in-memory RS256 keys in non-prod environments when PEM env vars are omitted
    if env_name != "prod" and (not app.config.get("JWT_PRIVATE_KEY_PEM") or not app.config.get("JWT_PUBLIC_KEY_PEM")):
        priv, pub = _generate_rsa_pair()
        app.config["JWT_PRIVATE_KEY_PEM"] = priv
        app.config["JWT_PUBLIC_KEY_PEM"] = pub

    # Initialize SQLAlchemy, Alembic migrations, and Redis/FakeRedis
    db.init_app(app)
    from . import models  

    migrate.init_app(app, db)
    init_redis(app)

    # Assign a per-request trace ID, expose it via X-Trace-Id, and emit request access logs
    @app.before_request
    def _assign_trace_id():
        g.trace_id = uuid.uuid4().hex
        g.request_start_time = time.perf_counter()

    @app.after_request
    def _add_trace_header(response):
        trace_id = getattr(g, "trace_id", None)
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        start = getattr(g, "request_start_time", None)
        duration_ms = round((time.perf_counter() - start) * 1000, 2) if start is not None else 0.0
        level = logging.ERROR if response.status_code >= 500 else (logging.WARNING if response.status_code >= 400 else logging.INFO)
        http_log.log(
            level,
            "%s %s -> %s (%.2fms)",
            request.method,
            request.path,
            response.status_code,
            duration_ms,
            extra={
                "trace_id": trace_id or "-",
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    # Register /api/v1 blueprints, RFC 9457 error handlers, and Flask CLI commands
    from .api import register_blueprints
    from .api.errors import register_error_handlers
    from .cli import register_cli

    register_blueprints(app)
    register_error_handlers(app)
    register_cli(app)

    return app
