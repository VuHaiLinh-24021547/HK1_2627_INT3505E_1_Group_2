"""Flask extensions: SQLAlchemy, Alembic Migrate, and Redis/FakeRedis client."""
from __future__ import annotations

from typing import Any

import fakeredis
import redis
from flask import Flask, current_app
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()


def init_redis(app: Flask) -> Any:
    """Initialize Redis client (or FakeRedis when USE_FAKE_REDIS is True)."""
    if app.config.get("USE_FAKE_REDIS", False):
        client = fakeredis.FakeRedis(decode_responses=True)
    else:
        redis_url = app.config.get("REDIS_URL", "redis://localhost:6379/0")
        client = redis.Redis.from_url(redis_url, decode_responses=True)
    app.extensions["redis"] = client
    return client


def get_redis() -> Any:
    """Return the active Redis (or FakeRedis) client from current_app."""
    return current_app.extensions["redis"]
