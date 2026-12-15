"""Redis-backed API rate limiting middleware for /api/v1/* and /api/v1/oauth/*."""
from __future__ import annotations

from flask import current_app, g, request

from ..exceptions import ApiError
from ..extensions import get_redis

RATE_LIMIT_PREFIX = "ratelimit:"
_EXEMPT_PREFIXES = ("/api/v1/health", "/api/v1/docs", "/api/v1/openapi.yaml")


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    return request.remote_addr or "unknown"


def enforce_rate_limit() -> None:
    """Enforce per-IP Redis rate limits for /api/v1/oauth/* and /api/v1/*."""
    cfg = current_app.config
    if not cfg.get("RATE_LIMIT_ENABLED", False):
        return

    path = request.path
    if not path.startswith("/api/v1/") or any(path.startswith(p) for p in _EXEMPT_PREFIXES):
        return

    window_sec = int(cfg.get("RATE_LIMIT_WINDOW_SEC", 60))
    if path.startswith("/api/v1/oauth/"):
        bucket = "oauth"
        limit = int(cfg.get("RATE_LIMIT_OAUTH_MAX", 20))
    else:
        bucket = "api"
        limit = int(cfg.get("RATE_LIMIT_API_MAX", 120))

    client_key = f"{RATE_LIMIT_PREFIX}{bucket}:{_client_ip()}"
    try:
        r = get_redis()
        count = int(r.incr(client_key))
        if count == 1:
            r.expire(client_key, window_sec)
        ttl = int(r.ttl(client_key))
        if ttl < 1:
            ttl = window_sec
    except Exception:
        # Fail-open if Redis is temporarily unreachable so health/API degrade gracefully.
        return

    remaining = max(0, limit - count)
    rl_headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(ttl),
    }
    g.rate_limit_headers = rl_headers

    if count > limit:
        raise ApiError(
            429,
            "RATE_LIMIT_EXCEEDED",
            f"Too many requests. Please retry after {ttl} seconds.",
            headers={**rl_headers, "Retry-After": str(ttl)},
            retryAfterSeconds=ttl,
        )
