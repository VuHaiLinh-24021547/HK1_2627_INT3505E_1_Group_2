"""Redis-backed Idempotency-Key (UUIDv4, 24h TTL, 409/202/422) for safe POST retries."""
from __future__ import annotations

import hashlib
import json
import uuid

from flask import Response

from ..extensions import get_redis
from .errors import ApiError

IDEM_PREFIX = "idem:"


def parse_idempotency_key(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    val = raw.strip()
    try:
        parsed = uuid.UUID(val)
    except ValueError:
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key header must be a valid UUID v4.") from None
    if parsed.version != 4:
        raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key header must be a valid UUID v4.")
    return str(parsed)


def compute_request_hash(method: str, path: str, body: bytes) -> str:
    canonical_body = body.strip()
    if canonical_body:
        try:
            parsed = json.loads(canonical_body)
            canonical_body = json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8")
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    h = hashlib.sha256()
    h.update(method.upper().encode("utf-8"))
    h.update(b":")
    h.update(path.encode("utf-8"))
    h.update(b":")
    h.update(canonical_body)
    return h.hexdigest()


def _redis_key(scope: str, key: str) -> str:
    return f"{IDEM_PREFIX}{scope}:{key}"


def begin_idempotency(scope: str, key: str, req_hash: str, ttl_sec: int) -> Response | None:
    r = get_redis()
    rkey = _redis_key(scope, key)
    placeholder = json.dumps({"state": "in_progress", "requestHash": req_hash})
    if r.set(rkey, placeholder, nx=True, ex=ttl_sec):
        return None

    raw = r.get(rkey)
    if not raw:
        r.set(rkey, placeholder, ex=ttl_sec)
        return None

    record = json.loads(raw)
    if record.get("requestHash") != req_hash:
        raise ApiError(
            422,
            "IDEMPOTENCY_KEY_REUSED",
            "Idempotency-Key was already used with a different request payload.",
        )

    if record.get("state") == "in_progress":
        raise ApiError(
            409,
            "IDEMPOTENCY_CONFLICT",
            "A request with this Idempotency-Key is still being processed.",
        )

    resp = Response(
        record.get("body", ""),
        status=int(record.get("status", 200)),
        mimetype="application/json",
    )
    for k, v in (record.get("headers") or {}).items():
        resp.headers[k] = v
    resp.headers["Idempotent-Replayed"] = "true"
    return resp


def complete_idempotency(
    scope: str,
    key: str,
    req_hash: str,
    status: int,
    body: str,
    headers: dict[str, str],
    ttl_sec: int,
) -> None:
    record = {
        "state": "completed",
        "requestHash": req_hash,
        "status": status,
        "body": body,
        "headers": headers,
    }
    get_redis().set(_redis_key(scope, key), json.dumps(record), ex=ttl_sec)


def abort_idempotency(scope: str, key: str) -> None:
    get_redis().delete(_redis_key(scope, key))
