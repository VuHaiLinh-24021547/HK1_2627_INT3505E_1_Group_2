"""Redis-backed API rate limiting and injection attempt detection for /api/v1/* and /api/v2/*."""
from __future__ import annotations

import logging
import re
from urllib.parse import unquote

from flask import current_app, g, request

from ..exceptions import ApiError
from ..extensions import get_redis
from ..metrics import record_security_event
from .versioning import is_supported_api_path

log = logging.getLogger("app.security")

RATE_LIMIT_PREFIX = "ratelimit:"
_EXEMPT_PREFIXES = (
    "/api/v1/health",
    "/api/v1/docs",
    "/api/v1/openapi.yaml",
    "/api/v2/health",
    "/api/v2/docs",
    "/api/v2/openapi.yaml",
    "/api/versions",
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sqli", re.compile(r"(?:\bunion\b\s+\bselect\b|'\s*or\s+['\d]+\s*=\s*['\d]+|;\s*drop\s+table\b)", re.IGNORECASE)),
    ("xss", re.compile(r"(?:<\s*script\b|javascript\s*:|on(?:error|load)\s*=)", re.IGNORECASE)),
    ("path_traversal", re.compile(r"(?:\.\./\.\.|%2e%2e%2f|\.\.\\\.\.)", re.IGNORECASE)),
    ("ssti", re.compile(r"\{\{.*(?:__class__|__mro__|__subclasses__|config\.items).*\}\}", re.IGNORECASE)),
)


def detect_injection_attempt() -> str | None:
    """Inspect request path, query string, and small body for common injection signatures."""
    if not is_supported_api_path(request.path):
        return None
    parts = [unquote(request.path), unquote(request.query_string.decode("utf-8", errors="ignore"))]
    if request.method in {"POST", "PUT", "PATCH"} and (request.content_length or 0) <= 16384:
        raw = request.get_data(cache=True)
        if raw:
            parts.append(raw.decode("utf-8", errors="ignore"))
    sample = "\n".join(parts)
    for vector, pattern in _INJECTION_PATTERNS:
        if pattern.search(sample):
            record_security_event("injection_attempt", vector)
            log.warning(
                "Potential %s injection attempt from ip=%s on %s %s",
                vector,
                _client_ip(),
                request.method,
                request.path,
            )
            return vector
    return None


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    return request.remote_addr or "unknown"


def enforce_rate_limit() -> None:
    """Enforce per-IP Redis rate limits for /api/v{1,2}/oauth/* and /api/v{1,2}/*."""
    cfg = current_app.config
    if not cfg.get("RATE_LIMIT_ENABLED", False):
        return

    path = request.path
    if not is_supported_api_path(path) or any(path.startswith(p) for p in _EXEMPT_PREFIXES):
        return

    window_sec = int(cfg.get("RATE_LIMIT_WINDOW_SEC", 60))
    if path.startswith("/api/v1/oauth/") or path.startswith("/api/v2/oauth/"):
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
        record_security_event("rate_limit", bucket)
        raise ApiError(
            429,
            "RATE_LIMIT_EXCEEDED",
            f"Too many requests. Please retry after {ttl} seconds.",
            headers={**rl_headers, "Retry-After": str(ttl)},
            retryAfterSeconds=ttl,
        )
