"""JWT RS256/ES256 issuing, Google OIDC JWKS verification, scope checks, and Redis jti revocation."""
from __future__ import annotations

import hashlib
import time
import uuid
from functools import wraps

import httpx
import jwt
from flask import current_app, g, request

from ..extensions import get_redis
from .errors import ApiError

REVOKED_JTI_PREFIX = "revoked:jti:"
JWKS_CACHE_TTL_SEC = 300


def _www_auth(error: str, description: str, scope: str | None = None) -> dict[str, str]:
    value = f'Bearer realm="lol-match-history", error="{error}", error_description="{description}"'
    if scope:
        value += f', scope="{scope}"'
    return {"WWW-Authenticate": value}


def _unauthorized(code: str, detail: str, error: str = "invalid_token") -> ApiError:
    return ApiError(401, code, detail, headers=_www_auth(error, detail))


def token_revocation_id(token: str, jti: str | None = None) -> str:
    if jti:
        return str(jti)
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def revoke_token(jti: str, exp: int | None = None) -> None:
    cfg = current_app.config
    if exp is not None:
        ttl = max(int(exp - time.time()), 1)
    else:
        ttl = int(cfg["JWT_ACCESS_TTL_SEC"])
    get_redis().set(f"{REVOKED_JTI_PREFIX}{jti}", "1", ex=ttl)


def is_token_revoked(jti: str) -> bool:
    return bool(get_redis().exists(f"{REVOKED_JTI_PREFIX}{jti}"))


def _fetch_jwks_keys(jwks_url: str, *, force_refresh: bool = False) -> dict[str, object]:
    cache = current_app.extensions.setdefault("jwks_cache", {})
    now = time.time()
    entry = cache.get(jwks_url)
    if not force_refresh and entry and now < entry["expires_at"]:
        return entry["keys"]

    try:
        resp = httpx.get(jwks_url, timeout=5.0)
        resp.raise_for_status()
        jwks_data = resp.json()
        jwk_set = jwt.PyJWKSet.from_dict(jwks_data)
    except Exception:
        raise ApiError(503, "JWKS_UNAVAILABLE", "Unable to fetch identity provider signing keys.") from None

    keys = {k.key_id: k.key for k in jwk_set.keys if k.key_id}
    cache[jwks_url] = {"keys": keys, "expires_at": now + JWKS_CACHE_TTL_SEC}
    return keys


def _get_jwks_signing_key(jwks_url: str, kid: str | None) -> object:
    if not kid:
        raise _unauthorized("INVALID_TOKEN", "The access token header is missing 'kid'.")
    keys = _fetch_jwks_keys(jwks_url, force_refresh=False)
    if kid not in keys:
        keys = _fetch_jwks_keys(jwks_url, force_refresh=True)
    if kid not in keys:
        raise _unauthorized("INVALID_TOKEN", "The token signing key 'kid' is unknown.")
    return keys[kid]


def issue_access_token(subject: str, scopes: list[str]) -> tuple[str, int]:
    cfg = current_app.config
    ttl = int(cfg["JWT_ACCESS_TTL_SEC"])
    now = int(time.time())
    claims = {
        "iss": cfg["JWT_ISSUER"],
        "aud": cfg["JWT_AUDIENCE"],
        "sub": subject,
        "client_id": subject,
        "iat": now,
        "nbf": now,
        "exp": now + ttl,
        "jti": uuid.uuid4().hex,
        "scope": " ".join(sorted(set(scopes))),
    }
    token = jwt.encode(claims, cfg["JWT_PRIVATE_KEY_PEM"], algorithm="RS256", headers={"kid": cfg["JWT_KID"]})
    return token, ttl


def decode_google_id_token(token: str) -> dict:
    cfg = current_app.config
    if not cfg.get("GOOGLE_OAUTH_ENABLED") or not cfg.get("GOOGLE_CLIENT_ID"):
        raise _unauthorized("INVALID_TOKEN", "Google OAuth authentication is not enabled.")

    allowed = cfg["JWT_ALGORITHMS"]
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise _unauthorized("INVALID_TOKEN", "The access token is malformed.") from None
    if header.get("alg") not in allowed:
        raise _unauthorized("INVALID_TOKEN", "The token signing algorithm is not allowed.")

    signing_key = _get_jwks_signing_key(cfg["GOOGLE_JWKS_URL"], header.get("kid"))
    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=allowed,
            audience=cfg["GOOGLE_CLIENT_ID"],
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.ExpiredSignatureError:
        raise _unauthorized("TOKEN_EXPIRED", "The access token has expired.") from None
    except jwt.ImmatureSignatureError:
        raise _unauthorized("INVALID_TOKEN", "The access token is not valid yet.") from None
    except jwt.InvalidAudienceError:
        raise _unauthorized("INVALID_TOKEN", "The access token audience is invalid.") from None
    except jwt.MissingRequiredClaimError as exc:
        raise _unauthorized("INVALID_TOKEN", f"The access token is missing the '{exc.claim}' claim.") from None
    except jwt.PyJWTError:
        raise _unauthorized("INVALID_TOKEN", "The access token signature is invalid.") from None

    if claims.get("iss") not in cfg["GOOGLE_ISSUERS"]:
        raise _unauthorized("INVALID_TOKEN", "The access token issuer is invalid.")

    if "email_verified" in claims and not claims["email_verified"]:
        raise _unauthorized("EMAIL_NOT_VERIFIED", "The Google account email is not verified.")

    rev_id = token_revocation_id(token, claims.get("jti"))
    if is_token_revoked(rev_id):
        raise _unauthorized("TOKEN_REVOKED", "The access token has been revoked.")

    if not claims.get("scope"):
        claims["scope"] = " ".join(sorted(set(cfg.get("GOOGLE_DEFAULT_SCOPES") or [])))
    claims["auth_provider"] = "google"
    return claims


def decode_token(token: str) -> dict:
    cfg = current_app.config
    allowed = cfg["JWT_ALGORITHMS"]
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise _unauthorized("INVALID_TOKEN", "The access token is malformed.") from None
    if header.get("alg") not in allowed:
        raise _unauthorized("INVALID_TOKEN", "The token signing algorithm is not allowed.")

    if cfg.get("GOOGLE_OAUTH_ENABLED") and cfg.get("GOOGLE_CLIENT_ID"):
        try:
            unverified_claims = jwt.decode(token, options={"verify_signature": False})
        except jwt.PyJWTError:
            raise _unauthorized("INVALID_TOKEN", "The access token is malformed.") from None
        if unverified_claims.get("iss") in cfg.get("GOOGLE_ISSUERS", []):
            return decode_google_id_token(token)

    jwks_url = cfg.get("JWT_JWKS_URL", "")
    if not cfg.get("ENABLE_DEV_OAUTH") and jwks_url and jwks_url != cfg.get("GOOGLE_JWKS_URL"):
        verify_key = _get_jwks_signing_key(jwks_url, header.get("kid"))
    else:
        verify_key = cfg["JWT_PUBLIC_KEY_PEM"]

    try:
        claims = jwt.decode(
            token,
            verify_key,
            algorithms=allowed,
            audience=cfg["JWT_AUDIENCE"],
            issuer=cfg["JWT_ISSUER"],
            options={"require": ["exp", "nbf", "iat", "iss", "aud", "sub", "jti"]},
        )
    except jwt.ExpiredSignatureError:
        raise _unauthorized("TOKEN_EXPIRED", "The access token has expired.") from None
    except jwt.ImmatureSignatureError:
        raise _unauthorized("INVALID_TOKEN", "The access token is not valid yet.") from None
    except jwt.InvalidAudienceError:
        raise _unauthorized("INVALID_TOKEN", "The access token audience is invalid.") from None
    except jwt.InvalidIssuerError:
        raise _unauthorized("INVALID_TOKEN", "The access token issuer is invalid.") from None
    except jwt.MissingRequiredClaimError as exc:
        raise _unauthorized("INVALID_TOKEN", f"The access token is missing the '{exc.claim}' claim.") from None
    except jwt.PyJWTError:
        raise _unauthorized("INVALID_TOKEN", "The access token signature is invalid.") from None

    if is_token_revoked(str(claims["jti"])):
        raise _unauthorized("TOKEN_REVOKED", "The access token has been revoked.")
    return claims


def authenticate_request() -> dict:
    if "access_token" in request.args:
        raise _unauthorized(
            "TOKEN_IN_QUERY_FORBIDDEN", "Access tokens must be sent in the Authorization header.", "invalid_request"
        )
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if not header:
        raise ApiError(
            401,
            "AUTHENTICATION_REQUIRED",
            "Missing Authorization: Bearer <token> header.",
            headers={"WWW-Authenticate": 'Bearer realm="lol-match-history"'},
        )
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized("INVALID_TOKEN", "Authorization header must use the Bearer scheme.", "invalid_request")
    return decode_token(token.strip())


def require_scopes(*required: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            claims = authenticate_request()
            granted = set((claims.get("scope") or "").split())
            missing = [s for s in required if s not in granted]
            if missing:
                detail = f"Missing required scope(s): {' '.join(missing)}."
                raise ApiError(
                    403,
                    "INSUFFICIENT_SCOPE",
                    detail,
                    headers=_www_auth("insufficient_scope", detail, " ".join(required)),
                    requiredScopes=list(required),
                )
            g.auth = claims
            return fn(*args, **kwargs)

        return wrapper

    return decorator
