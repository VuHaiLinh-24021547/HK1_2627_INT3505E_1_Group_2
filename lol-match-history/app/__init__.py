"""Flask application factory for RiftReview LoL Match History & Analytics API."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask, g

from .config import CONFIG_MAP, DevLiteConfig
from .extensions import db, init_redis, migrate


def _generate_rsa_pair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    return priv, pub


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__)
    env_name = (config_name or os.getenv("APP_ENV") or "devlite").strip().lower()
    cfg_cls = CONFIG_MAP.get(env_name, DevLiteConfig)
    app.config.from_object(cfg_cls)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Please configure it in .env or environment variables.")
    app.json.sort_keys = False
    app.json.ensure_ascii = False

    uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if uri.startswith("sqlite:///") and not uri.endswith(":memory:"):
        db_path = Path(uri.removeprefix("sqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    if not app.config.get("JWT_PRIVATE_KEY_PEM") or not app.config.get("JWT_PUBLIC_KEY_PEM"):
        priv, pub = _generate_rsa_pair()
        app.config["JWT_PRIVATE_KEY_PEM"] = priv
        app.config["JWT_PUBLIC_KEY_PEM"] = pub

    db.init_app(app)
    from . import models  # noqa: F401

    migrate.init_app(app, db)
    init_redis(app)

    @app.before_request
    def _assign_trace_id():
        g.trace_id = uuid.uuid4().hex

    @app.after_request
    def _add_trace_header(response):
        trace_id = getattr(g, "trace_id", None)
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        return response

    from .api import register_blueprints
    from .api.errors import register_error_handlers
    from .cli import register_cli

    register_blueprints(app)
    register_error_handlers(app)
    register_cli(app)

    return app
