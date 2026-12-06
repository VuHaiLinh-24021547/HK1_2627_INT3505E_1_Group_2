"""Application configuration for Dev (Postgres+Redis), DevLite (SQLite+FakeRedis), Test, and Prod."""
from __future__ import annotations

import json
import os
from pathlib import Path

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
    JSON_SORT_KEYS = False
    API_VERSION = "1.0.0"
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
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
    GOOGLE_OAUTH_ENABLED = os.getenv("GOOGLE_OAUTH_ENABLED", "true").lower() in {"1", "true", "yes"}
    JWT_JWKS_URL = os.getenv("JWT_JWKS_URL", "https://www.googleapis.com/oauth2/v3/certs")
    SYNC_MODE = os.getenv("SYNC_MODE", "rq")


CONFIG_MAP = {
    "dev": DevConfig,
    "devlite": DevLiteConfig,
    "test": TestConfig,
    "prod": ProdConfig,
}
