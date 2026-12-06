from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import respx
from cryptography.hazmat.primitives.asymmetric import rsa

from app.api.auth import revoke_token, token_revocation_id


def _make_google_rsa_jwk(kid: str = "google-test-kid"):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    jwk_dict = jwt.algorithms.RSAAlgorithm.to_jwk(public_key, as_dict=True)
    jwk_dict["kid"] = kid
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, {"keys": [jwk_dict]}


def _sign_google_id_token(
    private_key,
    *,
    kid: str = "google-test-kid",
    aud: str = "google-prod-client-id.apps.googleusercontent.com",
    iss: str = "https://accounts.google.com",
    sub: str = "google-user-123456",
    email: str = "player@example.com",
    email_verified: bool = True,
    nonce: str | None = None,
    exp_offset: int = 3600,
) -> str:
    now = int(time.time())
    claims = {
        "iss": iss,
        "aud": aud,
        "sub": sub,
        "email": email,
        "email_verified": email_verified,
        "name": "Rift Player",
        "picture": "https://example.com/avatar.png",
        "iat": now,
        "exp": now + exp_offset,
    }
    if nonce is not None:
        claims["nonce"] = nonce
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": kid})


def _enable_prod_google_oauth(app):
    app.config["ENABLE_DEV_OAUTH"] = False
    app.config["GOOGLE_OAUTH_ENABLED"] = True
    app.config["GOOGLE_CLIENT_ID"] = "google-prod-client-id.apps.googleusercontent.com"
    app.config["GOOGLE_CLIENT_SECRET"] = "google-prod-client-secret"
    app.config["GOOGLE_REDIRECT_URI"] = "https://api.riftreview.local/api/v1/oauth/google/callback"
    app.extensions.pop("jwks_cache", None)


def test_google_oauth_disabled_returns_404(app, client):
    app.config["GOOGLE_OAUTH_ENABLED"] = False
    r_login = client.get("/api/v1/oauth/google/login")
    assert r_login.status_code == 404
    assert r_login.get_json()["code"] == "GOOGLE_OAUTH_DISABLED"

    r_cb = client.get("/api/v1/oauth/google/callback?code=abc&state=xyz")
    assert r_cb.status_code == 404
    assert r_cb.get_json()["code"] == "GOOGLE_OAUTH_DISABLED"


def test_google_oauth_missing_credentials_returns_503(app, client):
    app.config["GOOGLE_OAUTH_ENABLED"] = True
    app.config["GOOGLE_CLIENT_ID"] = ""
    r_login = client.get("/api/v1/oauth/google/login")
    assert r_login.status_code == 503
    assert r_login.get_json()["code"] == "GOOGLE_OAUTH_NOT_CONFIGURED"


def test_google_oauth_full_prod_flow_and_api_access(app, client, seeded_db):
    _enable_prod_google_oauth(app)
    priv_key, jwks = _make_google_rsa_jwk()

    # Dev OAuth endpoint must be disabled in prod
    r_dev = client.post("/api/v1/oauth/tokens", json={"grant_type": "client_credentials"})
    assert r_dev.status_code == 404
    assert r_dev.get_json()["code"] == "OAUTH_ENDPOINT_DISABLED"

    # 1. Start Google login (302 redirect)
    r_login = client.get("/api/v1/oauth/google/login")
    assert r_login.status_code == 302
    loc = r_login.headers["Location"]
    parsed = urlparse(loc)
    qs = parse_qs(parsed.query)
    assert parsed.netloc == "accounts.google.com"
    assert qs["client_id"] == [app.config["GOOGLE_CLIENT_ID"]]
    assert qs["redirect_uri"] == [app.config["GOOGLE_REDIRECT_URI"]]
    assert qs["response_type"] == ["code"]
    state = qs["state"][0]
    nonce = qs["nonce"][0]

    # Also verify ?mode=json returns JSON URL
    r_json = client.get("/api/v1/oauth/google/login?mode=json")
    assert r_json.status_code == 200
    assert "authorizationUrl" in r_json.get_json()

    # 2. Callback exchanges code -> Google ID Token verified via JWKS
    id_token = _sign_google_id_token(priv_key, nonce=nonce)
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.post(app.config["GOOGLE_TOKEN_URL"]).mock(
            return_value=httpx.Response(200, json={"id_token": id_token, "token_type": "Bearer", "expires_in": 3600})
        )
        mock_http.get(app.config["GOOGLE_JWKS_URL"]).mock(return_value=httpx.Response(200, json=jwks))

        r_cb = client.get(f"/api/v1/oauth/google/callback?code=auth-code-123&state={state}")
        assert r_cb.status_code == 200
        assert r_cb.headers["Cache-Control"] == "no-store"
        body = r_cb.get_json()
        assert body["access_token"] == id_token
        assert body["token_type"] == "Bearer"
        assert body["user"]["email"] == "player@example.com"
        assert body["user"]["sub"] == "google-user-123456"

        # 3. Use Google ID Token directly as Bearer token on protected API (uses cached JWKS)
        r_api = client.get(
            f"/api/v1/players/{seeded_db}/matches",
            headers={"Authorization": f"Bearer {id_token}"},
        )
        assert r_api.status_code == 200
        assert len(r_api.get_json()["data"]) > 0

        # 4. State replay is rejected (one-time use)
        r_replay = client.get(f"/api/v1/oauth/google/callback?code=auth-code-123&state={state}")
        assert r_replay.status_code == 400
        assert r_replay.get_json()["code"] == "INVALID_OAUTH_STATE"

        # 5. Revoked Google ID token is rejected on subsequent API calls
        with app.app_context():
            revoke_token(token_revocation_id(id_token))
        r_revoked = client.get(
            f"/api/v1/players/{seeded_db}/matches",
            headers={"Authorization": f"Bearer {id_token}"},
        )
        assert r_revoked.status_code == 401
        assert r_revoked.get_json()["code"] == "TOKEN_REVOKED"


def test_google_id_token_validation_errors(app, client, seeded_db):
    _enable_prod_google_oauth(app)
    priv_key, jwks = _make_google_rsa_jwk()

    with respx.mock() as mock_http:
        mock_http.get(app.config["GOOGLE_JWKS_URL"]).mock(return_value=httpx.Response(200, json=jwks))

        # Wrong audience
        bad_aud = _sign_google_id_token(priv_key, aud="other-client-id")
        r_aud = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {bad_aud}"})
        assert r_aud.status_code == 401
        assert r_aud.get_json()["code"] == "INVALID_TOKEN"

        # Expired Google ID token
        expired = _sign_google_id_token(priv_key, exp_offset=-30)
        r_exp = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {expired}"})
        assert r_exp.status_code == 401
        assert r_exp.get_json()["code"] == "TOKEN_EXPIRED"

        # Unverified email
        unverified = _sign_google_id_token(priv_key, email_verified=False)
        r_email = client.get(
            f"/api/v1/players/{seeded_db}/matches",
            headers={"Authorization": f"Bearer {unverified}"},
        )
        assert r_email.status_code == 401
        assert r_email.get_json()["code"] == "EMAIL_NOT_VERIFIED"

        # Unknown kid
        unknown_kid = _sign_google_id_token(priv_key, kid="nonexistent-kid")
        r_kid = client.get(
            f"/api/v1/players/{seeded_db}/matches",
            headers={"Authorization": f"Bearer {unknown_kid}"},
        )
        assert r_kid.status_code == 401
        assert r_kid.get_json()["code"] == "INVALID_TOKEN"


def test_google_callback_errors(app, client):
    _enable_prod_google_oauth(app)
    priv_key, jwks = _make_google_rsa_jwk()

    # User denied consent on Google
    r_denied = client.get("/api/v1/oauth/google/callback?error=access_denied")
    assert r_denied.status_code == 401
    assert r_denied.get_json()["code"] == "GOOGLE_AUTH_DENIED"

    # Missing code/state
    r_missing = client.get("/api/v1/oauth/google/callback")
    assert r_missing.status_code == 400
    assert r_missing.get_json()["code"] == "INVALID_OAUTH_CALLBACK"

    # Nonce mismatch
    r_login = client.get("/api/v1/oauth/google/login?mode=json")
    state = r_login.get_json()["state"]
    wrong_nonce_token = _sign_google_id_token(priv_key, nonce="wrong-nonce")
    with respx.mock() as mock_http:
        mock_http.post(app.config["GOOGLE_TOKEN_URL"]).mock(
            return_value=httpx.Response(200, json={"id_token": wrong_nonce_token})
        )
        mock_http.get(app.config["GOOGLE_JWKS_URL"]).mock(return_value=httpx.Response(200, json=jwks))

        r_nonce = client.get(f"/api/v1/oauth/google/callback?code=code-1&state={state}")
        assert r_nonce.status_code == 401
        assert r_nonce.get_json()["code"] == "INVALID_NONCE"


def test_google_oauth_automatic_frontend_redirect_and_single_use_ticket(app, client):
    _enable_prod_google_oauth(app)
    priv_key, jwks = _make_google_rsa_jwk()

    # Disallowed redirect origin must be rejected (open-redirect protection)
    r_evil = client.get("/api/v1/oauth/google/login?mode=json&next=https://evil.example/cb")
    assert r_evil.status_code == 400
    assert r_evil.get_json()["code"] == "DISALLOWED_REDIRECT_ORIGIN"

    # Allowed frontend callback URL
    next_cb = "http://localhost:3000/api/auth/google/callback"
    r_login = client.get(f"/api/v1/oauth/google/login?mode=json&next={next_cb}")
    assert r_login.status_code == 200
    auth_url = r_login.get_json()["authorizationUrl"]
    qs = parse_qs(urlparse(auth_url).query)
    state = qs["state"][0]
    nonce = qs["nonce"][0]

    id_token = _sign_google_id_token(priv_key, nonce=nonce)
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.post(app.config["GOOGLE_TOKEN_URL"]).mock(
            return_value=httpx.Response(200, json={"id_token": id_token, "expires_in": 3600})
        )
        mock_http.get(app.config["GOOGLE_JWKS_URL"]).mock(return_value=httpx.Response(200, json=jwks))

        r_cb = client.get(f"/api/v1/oauth/google/callback?code=auth-code-auto&state={state}")
        assert r_cb.status_code == 302
        loc = r_cb.headers["Location"]
        assert loc.startswith(f"{next_cb}?ticket=")
        ticket = parse_qs(urlparse(loc).query)["ticket"][0]

    # First exchange succeeds and returns token + user
    r_ex1 = client.post("/api/v1/oauth/google/exchange", json={"ticket": ticket})
    assert r_ex1.status_code == 200
    assert r_ex1.headers["Cache-Control"] == "no-store"
    body = r_ex1.get_json()
    assert body["access_token"] == id_token
    assert body["user"]["email"] == "player@example.com"

    # Second exchange with the same ticket must fail (single-use)
    r_ex2 = client.post("/api/v1/oauth/google/exchange", json={"ticket": ticket})
    assert r_ex2.status_code == 401
    assert r_ex2.get_json()["code"] == "INVALID_OAUTH_TICKET"
