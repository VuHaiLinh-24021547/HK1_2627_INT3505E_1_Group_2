"""OAuth 2.0 Client Credentials token issuance and RFC 7009 token revocation."""
from __future__ import annotations

import hmac

import jwt
from flask import current_app, jsonify, request
from pydantic import BaseModel, ConfigDict, Field

from . import api_v1
from .auth import issue_access_token, revoke_token
from .errors import ApiError


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grant_type: str
    client_id: str | None = None
    client_secret: str | None = None
    scope: str | None = None


class RevocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1)
    token_type_hint: str | None = None
    client_id: str | None = None
    client_secret: str | None = None


def _ensure_dev_oauth_enabled() -> None:
    if not current_app.config.get("ENABLE_DEV_OAUTH", False):
        raise ApiError(404, "OAUTH_ENDPOINT_DISABLED", "Dev OAuth endpoint is disabled in this environment.")


def _parse_oauth_payload() -> dict:
    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ApiError(400, "MALFORMED_JSON", "Request body is not a valid JSON object.", error="invalid_request")
        return data
    if request.mimetype == "application/x-www-form-urlencoded":
        return request.form.to_dict()
    raise ApiError(
        415,
        "UNSUPPORTED_MEDIA_TYPE",
        "Use application/x-www-form-urlencoded or application/json.",
        error="invalid_request",
    )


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

    return jsonify({"revoked": revoked, "jti": jti}), 200
