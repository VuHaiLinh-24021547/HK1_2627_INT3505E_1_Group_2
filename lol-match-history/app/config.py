"""Application configuration for Dev (Postgres+Redis), DevLite (SQLite+FakeRedis), Test, and Prod."""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"

load_dotenv(BASE_DIR / ".env")

DEFAULT_SCOPES = ["players:read", "players:sync", "matches:read", "static:read"]


def _load_oauth_clients(raw: str | None) -> dict[str, dict]:
    """Parse JSON OAUTH_CLIENTS từ biến môi trường; trả về {} nếu chưa cấu hình."""
    if not raw or not raw.strip():
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("OAUTH_CLIENTS must be a JSON object mapping client_id to {secret, scopes}.")
    return parsed


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", str(1 * 1024 * 1024)))
    JSON_SORT_KEYS = False
    API_VERSION = "1.0.0"
    API_V2_VERSION = "2.0.0"
    API_V1_SUNSET = os.getenv("API_V1_SUNSET", "Wed, 31 Dec 2026 23:59:59 GMT")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
    LOG_TO_DB = os.getenv("LOG_TO_DB", "true").lower() in {"1", "true", "yes"}
    LOG_DB_LEVEL = os.getenv("LOG_DB_LEVEL", "INFO").upper()
    LOG_RETENTION_DAYS = int(os.getenv("LOG_RETENTION_DAYS", "7"))
    LOG_AUTO_PRUNE_ENABLED = os.getenv("LOG_AUTO_PRUNE_ENABLED", "true").lower() in {"1", "true", "yes"}
    LOG_PRUNE_INTERVAL_SEC = int(os.getenv("LOG_PRUNE_INTERVAL_SEC", "3600"))

    RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "true").lower() in {"1", "true", "yes"}
    RATE_LIMIT_WINDOW_SEC = int(os.getenv("RATE_LIMIT_WINDOW_SEC", "60"))
    RATE_LIMIT_OAUTH_MAX = int(os.getenv("RATE_LIMIT_OAUTH_MAX", "20"))
    RATE_LIMIT_API_MAX = int(os.getenv("RATE_LIMIT_API_MAX", "120"))
    METRICS_ENABLED = os.getenv("METRICS_ENABLED", "true").lower() in {"1", "true", "yes"}
    OTEL_ENABLED = os.getenv("OTEL_ENABLED", "true").lower() in {"1", "true", "yes"}
    OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "riftreview-api")
    OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    OTEL_CONSOLE_EXPORT = os.getenv("OTEL_CONSOLE_EXPORT", "false").lower() in {"1", "true", "yes"}
    PROBLEM_TYPE_BASE = os.getenv("PROBLEM_TYPE_BASE", "https://lol-match-history.local/errors/")

    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{INSTANCE_DIR / 'devlite.db'}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    USE_FAKE_REDIS = os.getenv("USE_FAKE_REDIS", "false").lower() in {"1", "true", "yes"}

    SYNC_MODE = os.getenv("SYNC_MODE", "rq")
    SYNC_COOLDOWN_SEC = int(os.getenv("SYNC_COOLDOWN_SEC", "120"))
    SYNC_JOB_TTL_SEC = int(os.getenv("SYNC_JOB_TTL_SEC", "86400"))
    IDEMPOTENCY_TTL_SEC = int(os.getenv("IDEMPOTENCY_TTL_SEC", "86400"))

    RIOT_API_KEY = os.getenv("RIOT_API_KEY", "")
    RIOT_RATE_LIMIT_SHORT_MAX = int(os.getenv("RIOT_RATE_LIMIT_SHORT_MAX", "20"))
    RIOT_RATE_LIMIT_SHORT_WINDOW = float(os.getenv("RIOT_RATE_LIMIT_SHORT_WINDOW", "1.0"))
    RIOT_RATE_LIMIT_LONG_MAX = int(os.getenv("RIOT_RATE_LIMIT_LONG_MAX", "100"))
    RIOT_RATE_LIMIT_LONG_WINDOW = float(os.getenv("RIOT_RATE_LIMIT_LONG_WINDOW", "120.0"))
    RIOT_HTTP_TIMEOUT_SEC = float(os.getenv("RIOT_HTTP_TIMEOUT_SEC", "10.0"))
    RIOT_MAX_RETRIES = int(os.getenv("RIOT_MAX_RETRIES", "3"))

    PLAYER_CACHE_TTL_SEC = int(os.getenv("PLAYER_CACHE_TTL_SEC", "300"))
    DDRAGON_BASE_URL = os.getenv("DDRAGON_BASE_URL", "https://ddragon.leagueoflegends.com")
    DDRAGON_CACHE_TTL_SEC = int(os.getenv("DDRAGON_CACHE_TTL_SEC", "86400"))
    ML_MODEL_PATH = os.getenv("ML_MODEL_PATH", str(INSTANCE_DIR / "ml" / "win_prob_model.pkl"))

    ENABLE_DEV_OAUTH = os.getenv("ENABLE_DEV_OAUTH", "true").lower() in {"1", "true", "yes"}
    JWT_ALGORITHMS = ["RS256", "ES256"]
    JWT_ISSUER = os.getenv("JWT_ISSUER", "http://127.0.0.1:5000")
    JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "lol-match-history-api")
    JWT_ACCESS_TTL_SEC = int(os.getenv("JWT_ACCESS_TTL_SEC", "900"))
    JWT_KID = os.getenv("JWT_KID", "lol-match-history-dev")
    JWT_JWKS_URL = os.getenv("JWT_JWKS_URL", "")
    JWT_PRIVATE_KEY_PEM = os.getenv("JWT_PRIVATE_KEY_PEM", "")
    JWT_PUBLIC_KEY_PEM = os.getenv("JWT_PUBLIC_KEY_PEM", "")

    GOOGLE_OAUTH_ENABLED = os.getenv("GOOGLE_OAUTH_ENABLED", "false").lower() in {"1", "true", "yes"}
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
    GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:5000/api/v1/oauth/google/callback")
    GOOGLE_JWKS_URL = os.getenv("GOOGLE_JWKS_URL", "https://www.googleapis.com/oauth2/v3/certs")
    GOOGLE_AUTH_URL = os.getenv("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
    GOOGLE_TOKEN_URL = os.getenv("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
    GOOGLE_ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
    GOOGLE_DEFAULT_SCOPES = os.getenv("GOOGLE_DEFAULT_SCOPES", " ".join(DEFAULT_SCOPES)).split()
    GOOGLE_STATE_TTL_SEC = int(os.getenv("GOOGLE_STATE_TTL_SEC", "600"))
    GOOGLE_TICKET_TTL_SEC = int(os.getenv("GOOGLE_TICKET_TTL_SEC", "60"))
    OAUTH_ALLOWED_NEXT_ORIGINS = [
        o.strip().rstrip("/")
        for o in os.getenv("OAUTH_ALLOWED_NEXT_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
        if o.strip()
    ]

    OAUTH_CLIENTS = _load_oauth_clients(os.getenv("OAUTH_CLIENTS"))


class DevConfig(Config):
    DEBUG = True
    USE_FAKE_REDIS = False
    SYNC_MODE = os.getenv("SYNC_MODE", "rq")


class DevLiteConfig(Config):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", f"sqlite:///{INSTANCE_DIR / 'devlite.db'}")
    USE_FAKE_REDIS = True
    SYNC_MODE = "thread"


class TestConfig(Config):
    TESTING = True
    LOG_LEVEL = "WARNING"
    LOG_TO_DB = False
    LOG_AUTO_PRUNE_ENABLED = False
    RATE_LIMIT_ENABLED = False
    SECRET_KEY = "test-secret-key"
    RIOT_API_KEY = ""
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    USE_FAKE_REDIS = True
    SYNC_MODE = "inline"
    ENABLE_DEV_OAUTH = True
    OAUTH_CLIENTS = {
        "demo-client": {"secret": "demo-secret", "scopes": DEFAULT_SCOPES},
        "other-client": {"secret": "other-secret", "scopes": DEFAULT_SCOPES},
        "readonly-client": {"secret": "readonly-secret", "scopes": ["matches:read"]},
    }


class ProdConfig(Config):
    DEBUG = False
    USE_FAKE_REDIS = False
    ENABLE_DEV_OAUTH = False
    LOG_DB_LEVEL = os.getenv("LOG_DB_LEVEL", "WARNING").upper()
    GOOGLE_OAUTH_ENABLED = os.getenv("GOOGLE_OAUTH_ENABLED", "true").lower() in {"1", "true", "yes"}
    JWT_JWKS_URL = os.getenv("JWT_JWKS_URL", "https://www.googleapis.com/oauth2/v3/certs")
    SYNC_MODE = os.getenv("SYNC_MODE", "rq")


CONFIG_MAP = {
    "dev": DevConfig,
    "devlite": DevLiteConfig,
    "test": TestConfig,
    "prod": ProdConfig,
}

_POSITIVE_CONFIG_KEYS = (
    "MAX_CONTENT_LENGTH",
    "SYNC_COOLDOWN_SEC",
    "SYNC_JOB_TTL_SEC",
    "IDEMPOTENCY_TTL_SEC",
    "RIOT_RATE_LIMIT_SHORT_MAX",
    "RIOT_RATE_LIMIT_SHORT_WINDOW",
    "RIOT_RATE_LIMIT_LONG_MAX",
    "RIOT_RATE_LIMIT_LONG_WINDOW",
    "RIOT_HTTP_TIMEOUT_SEC",
    "PLAYER_CACHE_TTL_SEC",
    "DDRAGON_CACHE_TTL_SEC",
    "JWT_ACCESS_TTL_SEC",
    "GOOGLE_STATE_TTL_SEC",
    "GOOGLE_TICKET_TTL_SEC",
    "RATE_LIMIT_WINDOW_SEC",
    "RATE_LIMIT_OAUTH_MAX",
    "RATE_LIMIT_API_MAX",
    "LOG_RETENTION_DAYS",
    "LOG_PRUNE_INTERVAL_SEC",
)


def validate_config(cfg: Mapping[str, Any], env_name: str) -> None:
    """Validate startup configuration invariants and fail fast on invalid values."""
    if not cfg.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Please configure it in .env or environment variables.")

    for key in _POSITIVE_CONFIG_KEYS:
        val = cfg.get(key)
        if val is not None and val <= 0:
            raise RuntimeError(f"Config '{key}' must be greater than 0 (got {val!r}).")

    retries = cfg.get("RIOT_MAX_RETRIES")
    if retries is not None and retries < 0:
        raise RuntimeError(f"Config 'RIOT_MAX_RETRIES' must be >= 0 (got {retries!r}).")

    if env_name == "prod":
        if cfg.get("ENABLE_DEV_OAUTH"):
            raise RuntimeError("ENABLE_DEV_OAUTH must be disabled in production mode.")
        has_jwt_key = bool(cfg.get("JWT_PUBLIC_KEY_PEM"))
        has_jwks = bool(cfg.get("JWT_JWKS_URL"))
        has_google = bool(cfg.get("GOOGLE_OAUTH_ENABLED") and cfg.get("GOOGLE_CLIENT_ID"))
        if not (has_jwt_key or has_jwks or has_google):
            raise RuntimeError(
                "Production mode requires JWT_PUBLIC_KEY_PEM, JWT_JWKS_URL, or GOOGLE_OAUTH_ENABLED with GOOGLE_CLIENT_ID."
            )
