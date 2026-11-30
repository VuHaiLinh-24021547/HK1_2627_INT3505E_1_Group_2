"""HMAC-signed opaque keyset cursor encoding and decoding."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json


def encode_cursor(game_creation: int, match_id: str, secret: str) -> str:
    payload = json.dumps({"gc": int(game_creation), "id": match_id}, separators=(",", ":")).encode()
    b64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), payload, hashlib.sha256).digest()[:12]
    ).rstrip(b"=").decode()
    return f"{b64}.{sig}"


def decode_cursor(cursor: str, secret: str) -> tuple[int, str]:
    try:
        body, sig = cursor.split(".", 1)
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except (ValueError, TypeError) as exc:
        raise ValueError("malformed cursor") from exc

    expected = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), payload, hashlib.sha256).digest()[:12]
    ).rstrip(b"=").decode()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("invalid cursor signature")

    try:
        data = json.loads(payload)
        gc = int(data["gc"])
        mid = str(data["id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("invalid cursor payload") from exc
    if not mid:
        raise ValueError("empty match id in cursor")
    return gc, mid

