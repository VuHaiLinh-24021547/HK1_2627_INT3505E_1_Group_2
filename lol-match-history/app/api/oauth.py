"""OAuth 2.0 Client Credentials, Google OIDC Authorization Code Flow, and RFC 7009 token revocation."""
from __future__ import annotations

import hmac
import json
import secrets
import time
from typing import Literal
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from flask import current_app, jsonify, redirect, request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..extensions import get_redis
from . import api_v1, api_v2
from .auth import decode_google_id_token, issue_access_token, revoke_token
from .common import validate_query_params
from .errors import ApiError

GOOGLE_STATE_PREFIX = "oauth:google:state:"
GOOGLE_TICKET_PREFIX = "oauth:google:ticket:"


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grant_type: str = Field(min_length=1, max_length=64, strict=True)
    client_id: str | None = Field(default=None, max_length=128, strict=True)
    client_secret: str | None = Field(default=None, max_length=256, strict=True)
    scope: str | None = Field(default=None, max_length=512, strict=True)


class RevocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=8192, strict=True)
    token_type_hint: Literal["access_token", "refresh_token"] | None = None
    client_id: str | None = Field(default=None, max_length=128, strict=True)
    client_secret: str | None = Field(default=None, max_length=256, strict=True)


class GoogleLoginQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["redirect", "json"] = "redirect"
    next: str | None = Field(default=None, max_length=2048)

    @field_validator("mode", mode="before")
    @classmethod
    def _normalize_mode(cls, v):
        if isinstance(v, str):
            return v.strip().lower()
        return v


class GoogleCallbackQuery(BaseModel):
    # Google OAuth appends standard OIDC params (scope, authuser, prompt, hd, iss); ignore unknown params
    # while validating lengths and rejecting duplicates via validate_query_params.
    model_config = ConfigDict(extra="ignore")
    code: str | None = Field(default=None, max_length=2048)
    state: str | None = Field(default=None, max_length=256)
    error: str | None = Field(default=None, max_length=256)
    error_description: str | None = Field(default=None, max_length=1024)


class GoogleExchangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(min_length=1, max_length=256, strict=True)

    @field_validator("ticket")
    @classmethod
    def _strip_ticket(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("ticket must not be blank")
        return cleaned


def _ensure_dev_oauth_enabled() -> None:
    if not current_app.config.get("ENABLE_DEV_OAUTH", False):
        raise ApiError(404, "OAUTH_ENDPOINT_DISABLED", "Dev OAuth endpoint is disabled in this environment.")


def _parse_oauth_payload() -> dict:
    if not request.is_json:
        raise ApiError(
            415,
            "UNSUPPORTED_MEDIA_TYPE",
            "Content-Type must be application/json.",
            error="invalid_request",
        )
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "MALFORMED_JSON", "Request body is not a valid JSON object.", error="invalid_request")
    return data


def _authenticate_oauth_client(body_client_id: str | None, body_secret: str | None) -> tuple[str, dict]:
    client_id, secret = body_client_id, body_secret
    if request.authorization and request.authorization.type == "basic":
        client_id = request.authorization.username
        secret = request.authorization.password

    clients = current_app.config.get("OAUTH_CLIENTS") or {}
    client = clients.get(client_id or "")
    if not client or secret is None or not hmac.compare_digest(str(secret), str(client.get("secret", ""))):
        raise ApiError(
            401,
            "INVALID_CLIENT",
            "Client authentication failed.",
            headers={"WWW-Authenticate": 'Basic realm="lol-match-history"'},
            error="invalid_client",
        )
    return str(client_id), client


@api_v1.post("/oauth/tokens")
@api_v2.post("/oauth/tokens")
def create_token():
    _ensure_dev_oauth_enabled()
    data = _parse_oauth_payload()
    req = TokenRequest.model_validate(data)
    if req.grant_type != "client_credentials":
        raise ApiError(
            400,
            "UNSUPPORTED_GRANT_TYPE",
            "Only grant_type=client_credentials is supported.",
            error="unsupported_grant_type",
        )

    client_id, client = _authenticate_oauth_client(req.client_id, req.client_secret)

    allowed = set(client.get("scopes") or [])
    requested = set(req.scope.split()) if req.scope else allowed
    if not requested <= allowed:
        raise ApiError(
            400,
            "INVALID_SCOPE",
            f"Scope(s) not allowed for this client: {' '.join(sorted(requested - allowed))}.",
            error="invalid_scope",
        )

    token, ttl = issue_access_token(client_id, sorted(requested))
    resp = jsonify(
        {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": ttl,
            "scope": " ".join(sorted(requested)),
        }
    )
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp, 200


@api_v1.post("/oauth/revocations")
@api_v2.post("/oauth/revocations")
def revoke_oauth_token():
    _ensure_dev_oauth_enabled()
    data = _parse_oauth_payload()
    req = RevocationRequest.model_validate(data)
    _authenticate_oauth_client(req.client_id, req.client_secret)

    cfg = current_app.config
    jti: str | None = None
    revoked = False
    try:
        header = jwt.get_unverified_header(req.token)
        if header.get("alg") in cfg["JWT_ALGORITHMS"]:
            claims = jwt.decode(
                req.token,
                cfg["JWT_PUBLIC_KEY_PEM"],
                algorithms=cfg["JWT_ALGORITHMS"],
                audience=cfg["JWT_AUDIENCE"],
                issuer=cfg["JWT_ISSUER"],
                options={"verify_exp": False, "verify_nbf": False},
            )
            raw_jti = claims.get("jti")
            if raw_jti:
                jti = str(raw_jti)
                exp_val = claims.get("exp")
                revoke_token(jti, int(exp_val) if exp_val is not None else None)
                revoked = True
    except jwt.PyJWTError:
        # Per RFC 7009 Section 2.2, invalid/unknown tokens still return 200 OK.
        revoked = False
        jti = None

    resp = jsonify({"revoked": revoked, "jti": jti})
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp, 200


def _ensure_google_oauth_enabled(*, require_secret: bool = False) -> None:
    cfg = current_app.config
    if not cfg.get("GOOGLE_OAUTH_ENABLED", False):
        raise ApiError(404, "GOOGLE_OAUTH_DISABLED", "Google OAuth is disabled in this environment.")
    if not cfg.get("GOOGLE_CLIENT_ID") or (require_secret and not cfg.get("GOOGLE_CLIENT_SECRET")):
        raise ApiError(503, "GOOGLE_OAUTH_NOT_CONFIGURED", "Google OAuth client credentials are not configured.")


def _validate_next_url(raw_next: str | None) -> str | None:
    if not raw_next or not raw_next.strip():
        return None
    candidate = raw_next.strip()
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ApiError(400, "INVALID_REDIRECT_TARGET", "The 'next' redirect URL is invalid.")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    allowed = current_app.config.get("OAUTH_ALLOWED_NEXT_ORIGINS") or []
    if origin not in allowed:
        raise ApiError(
            400,
            "DISALLOWED_REDIRECT_ORIGIN",
            f"Redirect origin '{origin}' is not in OAUTH_ALLOWED_NEXT_ORIGINS.",
        )
    return candidate


@api_v1.get("/oauth/google/login")
@api_v2.get("/oauth/google/login")
def google_oauth_login():
    _ensure_google_oauth_enabled(require_secret=False)
    cfg = current_app.config
    q = validate_query_params(GoogleLoginQuery)
    next_url = _validate_next_url(q.next)
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    ttl = int(cfg.get("GOOGLE_STATE_TTL_SEC", 600))
    state_payload = json.dumps({"nonce": nonce, "next": next_url})
    get_redis().set(f"{GOOGLE_STATE_PREFIX}{state}", state_payload, ex=ttl)

    params = urlencode(
        {
            "client_id": cfg["GOOGLE_CLIENT_ID"],
            "redirect_uri": cfg["GOOGLE_REDIRECT_URI"],
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    auth_url = f"{cfg['GOOGLE_AUTH_URL']}?{params}"
    if q.mode == "json":
        resp = jsonify({"authorizationUrl": auth_url, "state": state})
        resp.headers["Cache-Control"] = "no-store"
        return resp, 200
    return redirect(auth_url, code=302)


@api_v1.get("/oauth/google/callback")
@api_v2.get("/oauth/google/callback")
def google_oauth_callback():
    _ensure_google_oauth_enabled(require_secret=True)
    cfg = current_app.config
    q = validate_query_params(GoogleCallbackQuery)

    if q.error:
        err_desc = q.error_description or q.error
        raise ApiError(401, "GOOGLE_AUTH_DENIED", f"Google authentication failed: {err_desc}")

    code = (q.code or "").strip()
    state = (q.state or "").strip()
    if not code or not state:
        raise ApiError(400, "INVALID_OAUTH_CALLBACK", "Missing required 'code' or 'state' query parameter.")

    redis_client = get_redis()
    state_key = f"{GOOGLE_STATE_PREFIX}{state}"
    raw_state = redis_client.get(state_key)
    if raw_state is None:
        raise ApiError(400, "INVALID_OAUTH_STATE", "OAuth state is invalid or has expired.")
    redis_client.delete(state_key)
    if isinstance(raw_state, bytes):
        raw_state = raw_state.decode("utf-8")

    next_url: str | None = None
    expected_nonce = str(raw_state)
    if expected_nonce.startswith("{"):
        try:
            parsed_state = json.loads(expected_nonce)
            expected_nonce = str(parsed_state.get("nonce", ""))
            next_url = parsed_state.get("next")
        except (json.JSONDecodeError, TypeError):
            raise ApiError(400, "INVALID_OAUTH_STATE", "OAuth state payload is corrupted.") from None

    try:
        token_resp = httpx.post(
            cfg["GOOGLE_TOKEN_URL"],
            data={
                "code": code,
                "client_id": cfg["GOOGLE_CLIENT_ID"],
                "client_secret": cfg["GOOGLE_CLIENT_SECRET"],
                "redirect_uri": cfg["GOOGLE_REDIRECT_URI"],
                "grant_type": "authorization_code",
            },
            timeout=10.0,
        )
    except httpx.HTTPError:
        raise ApiError(502, "GOOGLE_TOKEN_EXCHANGE_FAILED", "Unable to reach Google token endpoint.") from None

    if token_resp.status_code != 200:
        raise ApiError(502, "GOOGLE_TOKEN_EXCHANGE_FAILED", "Google rejected the authorization code exchange.")

    payload = token_resp.json()
    id_token = payload.get("id_token")
    if not id_token:
        raise ApiError(502, "GOOGLE_TOKEN_EXCHANGE_FAILED", "Google token response did not include an id_token.")

    claims = decode_google_id_token(id_token)
    if not hmac.compare_digest(str(claims.get("nonce", "")), str(expected_nonce)):
        raise ApiError(401, "INVALID_NONCE", "The Google ID token nonce does not match.")

    expires_in = max(int(claims["exp"] - time.time()), 0)
    session_payload = {
        "access_token": id_token,
        "id_token": id_token,
        "token_type": "Bearer",
        "expires_in": expires_in,
        "scope": claims.get("scope", ""),
        "user": {
            "sub": claims.get("sub"),
            "email": claims.get("email"),
            "emailVerified": claims.get("email_verified"),
            "name": claims.get("name"),
            "picture": claims.get("picture"),
        },
    }

    if next_url:
        ticket = secrets.token_urlsafe(32)
        ticket_ttl = int(cfg.get("GOOGLE_TICKET_TTL_SEC", 60))
        redis_client.set(f"{GOOGLE_TICKET_PREFIX}{ticket}", json.dumps(session_payload), ex=ticket_ttl)
        sep = "&" if "?" in next_url else "?"
        resp = redirect(f"{next_url}{sep}{urlencode({'ticket': ticket})}", code=302)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    resp = jsonify(session_payload)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp, 200


@api_v1.post("/oauth/google/exchange")
@api_v2.post("/oauth/google/exchange")
def google_oauth_exchange_ticket():
    """Redeem a single-use short-lived OAuth handoff ticket from the frontend BFF."""
    _ensure_google_oauth_enabled(require_secret=False)
    data = _parse_oauth_payload()
    req = GoogleExchangeRequest.model_validate(data)
    ticket = req.ticket

    redis_client = get_redis()
    ticket_key = f"{GOOGLE_TICKET_PREFIX}{ticket}"
    raw_payload = redis_client.get(ticket_key)
    if raw_payload is None:
        raise ApiError(401, "INVALID_OAUTH_TICKET", "OAuth handoff ticket is invalid or has expired.")
    redis_client.delete(ticket_key)
    if isinstance(raw_payload, bytes):
        raw_payload = raw_payload.decode("utf-8")

    resp = jsonify(json.loads(raw_payload))
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp, 200
