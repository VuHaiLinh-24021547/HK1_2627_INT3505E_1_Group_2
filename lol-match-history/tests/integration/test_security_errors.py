from __future__ import annotations

import base64
import json
import time
import uuid

import jwt

from app.api.pagination import encode_cursor
from app.extensions import db, get_redis
from app.models import Match, MatchParticipant, MatchTimeline, Player, StaticAsset
from tests.conftest import TEST_PUUID


def test_swagger_ui_and_openapi_spec(client):
    r_spec = client.get("/api/v1/openapi.yaml")
    assert r_spec.status_code == 200
    assert "openapi: 3.0.3" in r_spec.get_data(as_text=True)

    r_docs = client.get("/api/v1/docs/")
    assert r_docs.status_code == 200
    assert r_docs.mimetype == "text/html"
    assert "/api/v1/openapi.yaml" in r_docs.get_data(as_text=True)

    r_redir = client.get("/docs")
    assert r_redir.status_code == 302
    assert r_redir.headers["Location"].endswith("/api/v1/docs/")


def test_health_endpoint_ok_and_degraded(app, client, monkeypatch):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok"
    assert body["database"] == "up"
    assert body["redis"] == "up"
    assert body["syncMode"] == "inline"
    assert "timestamp" in body

    # Simulate Redis failure -> 503 degraded
    class _BrokenRedis:
        def ping(self):
            raise RuntimeError("redis down")

    orig_redis = app.extensions["redis"]
    app.extensions["redis"] = _BrokenRedis()
    try:
        r_deg = client.get("/api/v1/health")
        assert r_deg.status_code == 503
        deg = r_deg.get_json()
        assert deg["status"] == "degraded"
        assert deg["redis"] == "down"
        assert deg["database"] == "up"
    finally:
        app.extensions["redis"] = orig_redis


def test_oauth_tokens_and_revocations(app, client, seeded_db):
    # JSON request
    r_tok = client.post(
        "/api/v1/oauth/tokens",
        json={"grant_type": "client_credentials", "client_id": "demo-client", "client_secret": "demo-secret"},
    )
    assert r_tok.status_code == 200
    assert r_tok.headers["Cache-Control"] == "no-store"
    assert r_tok.headers["Pragma"] == "no-cache"
    token = r_tok.get_json()["access_token"]
    assert token

    # JSON + HTTP Basic Auth
    basic = base64.b64encode(b"demo-client:demo-secret").decode()
    r_basic = client.post(
        "/api/v1/oauth/tokens",
        json={"grant_type": "client_credentials", "scope": "matches:read"},
        headers={"Authorization": f"Basic {basic}"},
    )
    assert r_basic.status_code == 200
    assert r_basic.get_json()["scope"] == "matches:read"

    # Form-urlencoded is rejected with 415
    r_form = client.post(
        "/api/v1/oauth/tokens",
        data={"grant_type": "client_credentials"},
        headers={"Authorization": f"Basic {basic}"},
    )
    assert r_form.status_code == 415

    # Unsupported grant_type -> 400
    r_grant = client.post(
        "/api/v1/oauth/tokens",
        json={"grant_type": "password", "client_id": "demo-client", "client_secret": "demo-secret"},
    )
    assert r_grant.status_code == 400
    assert r_grant.get_json()["code"] == "UNSUPPORTED_GRANT_TYPE"

    # Disallowed scope -> 400
    r_scope = client.post(
        "/api/v1/oauth/tokens",
        json={
            "grant_type": "client_credentials",
            "client_id": "readonly-client",
            "client_secret": "readonly-secret",
            "scope": "players:sync",
        },
    )
    assert r_scope.status_code == 400
    assert r_scope.get_json()["code"] == "INVALID_SCOPE"

    # Wrong Content-Type -> 415
    r_ct = client.post("/api/v1/oauth/tokens", data="plain", content_type="text/plain")
    assert r_ct.status_code == 415

    # Malformed JSON -> 400
    r_mal = client.post("/api/v1/oauth/tokens", data="{bad", content_type="application/json")
    assert r_mal.status_code == 400
    assert r_mal.get_json()["code"] == "MALFORMED_JSON"

    # Wrong client_secret -> 401 RFC 9457 + WWW-Authenticate
    r_bad = client.post(
        "/api/v1/oauth/tokens",
        json={"grant_type": "client_credentials", "client_id": "demo-client", "client_secret": "wrong"},
    )
    assert r_bad.status_code == 401
    assert r_bad.mimetype == "application/problem+json"
    assert r_bad.get_json()["code"] == "INVALID_CLIENT"
    assert "Basic" in r_bad.headers["WWW-Authenticate"]

    # Revoke valid token -> 200 + subsequent request rejected with 401 TOKEN_REVOKED
    r_rev = client.post(
        "/api/v1/oauth/revocations",
        json={"token": token, "client_id": "demo-client", "client_secret": "demo-secret"},
    )
    assert r_rev.status_code == 200
    rev_body = r_rev.get_json()
    assert rev_body["revoked"] is True
    assert rev_body["jti"]

    r_after = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {token}"})
    assert r_after.status_code == 401
    assert r_after.get_json()["code"] == "TOKEN_REVOKED"

    # RFC 7009: revoking unknown/malformed token still returns 200
    r_rev_bad = client.post(
        "/api/v1/oauth/revocations",
        json={"token": "not-a-jwt", "client_id": "demo-client", "client_secret": "demo-secret"},
    )
    assert r_rev_bad.status_code == 200
    assert r_rev_bad.get_json() == {"revoked": False, "jti": None}

    # Disabled in production mode -> 404
    app.config["ENABLE_DEV_OAUTH"] = False
    try:
        r_off = client.post("/api/v1/oauth/tokens", json={"grant_type": "client_credentials"})
        assert r_off.status_code == 404
        assert r_off.get_json()["code"] == "OAUTH_ENDPOINT_DISABLED"
    finally:
        app.config["ENABLE_DEV_OAUTH"] = True


def test_jwt_verification_edge_cases(app, client, seeded_db):
    cfg = app.config
    now = int(time.time())
    base_claims = {
        "iss": cfg["JWT_ISSUER"],
        "aud": cfg["JWT_AUDIENCE"],
        "sub": "demo-client",
        "iat": now,
        "nbf": now,
        "exp": now + 300,
        "jti": uuid.uuid4().hex,
        "scope": "matches:read",
    }

    # alg: none
    none_tok = jwt.encode(base_claims, key="", algorithm="none")
    r_none = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {none_tok}"})
    assert r_none.status_code == 401
    assert r_none.get_json()["code"] == "INVALID_TOKEN"

    # HS256 key confusion attempt
    hs_tok = jwt.encode(base_claims, key="some-hmac-secret-at-least-32-bytes!!", algorithm="HS256")
    r_hs = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {hs_tok}"})
    assert r_hs.status_code == 401

    # Expired token -> TOKEN_EXPIRED
    exp_tok = jwt.encode({**base_claims, "exp": now - 10, "iat": now - 60, "nbf": now - 60}, cfg["JWT_PRIVATE_KEY_PEM"], algorithm="RS256")
    r_exp = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {exp_tok}"})
    assert r_exp.status_code == 401
    assert r_exp.get_json()["code"] == "TOKEN_EXPIRED"

    # Future nbf -> INVALID_TOKEN
    nbf_tok = jwt.encode({**base_claims, "nbf": now + 600}, cfg["JWT_PRIVATE_KEY_PEM"], algorithm="RS256")
    r_nbf = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {nbf_tok}"})
    assert r_nbf.status_code == 401

    # Wrong audience -> INVALID_TOKEN
    aud_tok = jwt.encode({**base_claims, "aud": "wrong-aud"}, cfg["JWT_PRIVATE_KEY_PEM"], algorithm="RS256")
    r_aud = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {aud_tok}"})
    assert r_aud.status_code == 401

    # Wrong issuer -> INVALID_TOKEN
    iss_tok = jwt.encode({**base_claims, "iss": "http://evil.local"}, cfg["JWT_PRIVATE_KEY_PEM"], algorithm="RS256")
    r_iss = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {iss_tok}"})
    assert r_iss.status_code == 401

    # Missing required claim (jti) -> INVALID_TOKEN
    no_jti = dict(base_claims)
    no_jti.pop("jti")
    mj_tok = jwt.encode(no_jti, cfg["JWT_PRIVATE_KEY_PEM"], algorithm="RS256")
    r_mj = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": f"Bearer {mj_tok}"})
    assert r_mj.status_code == 401

    # Malformed token & non-Bearer scheme
    r_mal = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": "Bearer not.a.jwt"})
    assert r_mal.status_code == 401
    r_scheme = client.get(f"/api/v1/players/{seeded_db}/matches", headers={"Authorization": "Basic abc"})
    assert r_scheme.status_code == 401


def test_get_player_matches_cursor_pagination_and_filters(app, client, auth_headers, seeded_db):
    headers = auth_headers(["matches:read"])

    # Page 1
    r1 = client.get(f"/api/v1/players/{seeded_db}/matches?limit=5", headers=headers)
    assert r1.status_code == 200
    b1 = r1.get_json()
    assert len(b1["data"]) == 5
    assert b1["summary"]["games"] == 10
    assert b1["summary"]["wins"] == 5
    assert b1["summary"]["losses"] == 5
    assert b1["pagination"]["hasMore"] is True
    cursor = b1["pagination"]["nextCursor"]
    assert cursor
    assert len(b1["data"][0]["participants"]) == 2
    assert b1["data"][0]["player"]["keystoneId"] == 8008

    # Page 2
    r2 = client.get(f"/api/v1/players/{seeded_db}/matches?limit=5&cursor={cursor}", headers=headers)
    assert r2.status_code == 200
    b2 = r2.get_json()
    assert len(b2["data"]) == 5
    assert b2["pagination"]["hasMore"] is False
    assert b2["pagination"]["nextCursor"] is None
    assert {m["matchId"] for m in b1["data"]}.isdisjoint({m["matchId"] for m in b2["data"]})

    # Filter by queueId and championId
    r_f = client.get(f"/api/v1/players/{seeded_db}/matches?queueId=420&championId=157", headers=headers)
    assert r_f.status_code == 200
    bf = r_f.get_json()
    assert bf["summary"]["games"] == 2
    assert all(m["queueId"] == 420 and m["player"]["championId"] == 157 for m in bf["data"])

    # Empty filter result
    r_empty = client.get(f"/api/v1/players/{seeded_db}/matches?championId=9999", headers=headers)
    assert r_empty.status_code == 200
    assert r_empty.get_json()["summary"]["games"] == 0
    assert r_empty.get_json()["data"] == []

    # Unknown player -> 404
    r_404 = client.get("/api/v1/players/unknown-puuid/matches", headers=headers)
    assert r_404.status_code == 404
    assert r_404.get_json()["code"] == "PLAYER_NOT_FOUND"

    # Duplicate query param -> 400
    r_dup = client.get(f"/api/v1/players/{seeded_db}/matches?limit=5&limit=10", headers=headers)
    assert r_dup.status_code == 400
    assert r_dup.get_json()["code"] == "DUPLICATE_QUERY_PARAMETER"

    # Unknown query param & invalid limit -> 400
    r_bad_q = client.get(f"/api/v1/players/{seeded_db}/matches?foo=bar", headers=headers)
    assert r_bad_q.status_code == 400
    assert r_bad_q.mimetype == "application/problem+json"
    assert r_bad_q.get_json()["code"] == "UNSUPPORTED_QUERY_PARAMETER"

    r_bad_lim = client.get(f"/api/v1/players/{seeded_db}/matches?limit=999", headers=headers)
    assert r_bad_lim.status_code == 400
    assert r_bad_lim.get_json()["code"] == "INVALID_QUERY_PARAMETER"

    # Tampered cursor -> 400
    r_bad_c = client.get(f"/api/v1/players/{seeded_db}/matches?cursor=tampered", headers=headers)
    assert r_bad_c.status_code == 400
    assert r_bad_c.get_json()["code"] == "INVALID_CURSOR"

    # Wrong signature cursor -> 400
    wrong_sig = encode_cursor(1763700000000, "VN2_1", "wrong-secret")
    r_wsig = client.get(f"/api/v1/players/{seeded_db}/matches?cursor={wrong_sig}", headers=headers)
    assert r_wsig.status_code == 400
    assert r_wsig.get_json()["code"] == "INVALID_CURSOR"


def test_sync_jobs_idempotency_cooldown_and_object_level_auth(app, client, auth_headers, seeded_db):
    headers = auth_headers(["players:sync"], sub="demo-client")
    other_headers = auth_headers(["players:sync"], sub="other-client")
    idem_key = str(uuid.uuid4())

    # Invalid Idempotency-Key (not UUIDv4) -> 400
    r_bad_idem = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2", "count": 20},
        headers={**headers, "Idempotency-Key": "not-a-uuid"},
    )
    assert r_bad_idem.status_code == 400
    assert r_bad_idem.get_json()["code"] == "INVALID_IDEMPOTENCY_KEY"

    # Region mismatch -> 422 (and must NOT lock idempotency key or trigger cooldown)
    r_reg = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "kr", "count": 20},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    assert r_reg.status_code == 422
    assert r_reg.get_json()["code"] == "REGION_MISMATCH"

    # Create sync job -> 202 + Location
    r1 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2", "count": 20},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    assert r1.status_code == 202
    assert r1.headers["Location"].startswith("/api/v1/sync-jobs/")
    job_body = r1.get_json()
    job_id = job_body["jobId"]
    assert "createdBy" not in job_body

    # GET /sync-jobs/<jobId> by owner -> 200
    r_get = client.get(f"/api/v1/sync-jobs/{job_id}", headers=headers)
    assert r_get.status_code == 200
    assert r_get.get_json()["jobId"] == job_id
    assert r_get.get_json()["status"] == "queued"

    # Object-level authorization: GET /sync-jobs/<jobId> by another client -> 404
    r_bola = client.get(f"/api/v1/sync-jobs/{job_id}", headers=other_headers)
    assert r_bola.status_code == 404
    assert r_bola.get_json()["code"] == "SYNC_JOB_NOT_FOUND"

    # GET unknown job -> 404
    r_nf = client.get("/api/v1/sync-jobs/doesnotexist", headers=headers)
    assert r_nf.status_code == 404

    # Replay same key + same body -> 202 Idempotent-Replayed
    r_rep = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2", "count": 20},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    assert r_rep.status_code == 202
    assert r_rep.headers.get("Idempotent-Replayed") == "true"
    assert r_rep.get_json()["jobId"] == job_id

    # Same key + different body -> 422 RFC 9457
    r_reuse = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2", "count": 10},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    assert r_reuse.status_code == 422
    assert r_reuse.mimetype == "application/problem+json"
    assert r_reuse.get_json()["code"] == "IDEMPOTENCY_KEY_REUSED"

    # Concurrent in-progress Idempotency-Key -> 409 Conflict
    inflight_key = str(uuid.uuid4())
    with app.app_context():
        from app.api.idempotency import compute_request_hash

        req_body = json.dumps({"region": "vn2", "count": 20}).encode()
        req_hash = compute_request_hash("POST", f"/api/v1/players/{seeded_db}/sync-jobs", req_body)
        get_redis().set(
            f"idem:demo-client:sync-jobs:{seeded_db}:{inflight_key}",
            json.dumps({"state": "in_progress", "requestHash": req_hash}),
            ex=60,
        )
    r_409 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2", "count": 20},
        headers={**headers, "Idempotency-Key": inflight_key},
    )
    assert r_409.status_code == 409
    assert r_409.get_json()["code"] == "IDEMPOTENCY_CONFLICT"

    # New key immediately -> 429 cooldown RFC 9457 + Retry-After
    r_429 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2", "count": 20},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r_429.status_code == 429
    assert r_429.mimetype == "application/problem+json"
    assert int(r_429.headers["Retry-After"]) > 0
    assert r_429.get_json()["code"] == "SYNC_COOLDOWN_ACTIVE"
    assert r_429.get_json()["retryAfterSeconds"] > 0

    # Unknown player -> 404
    r_no_p = client.post("/api/v1/players/unknown-puuid/sync-jobs", json={}, headers=headers)
    assert r_no_p.status_code == 404
    assert r_no_p.get_json()["code"] == "PLAYER_NOT_FOUND"


def test_auth_and_rfc9457_errors(app, client, auth_headers, seeded_db):
    # Missing token -> 401 + WWW-Authenticate
    r_missing = client.get(f"/api/v1/players/{seeded_db}/matches")
    assert r_missing.status_code == 401
    assert r_missing.mimetype == "application/problem+json"
    assert "Bearer" in r_missing.headers["WWW-Authenticate"]
    assert r_missing.get_json()["traceId"]

    # Token in query string -> 401
    r_qs = client.get(f"/api/v1/players/{seeded_db}/matches?access_token=abc")
    assert r_qs.status_code == 401
    assert r_qs.get_json()["code"] == "TOKEN_IN_QUERY_FORBIDDEN"

    # Insufficient scope -> 403
    r_403 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "vn2"},
        headers=auth_headers(["matches:read"]),
    )
    assert r_403.status_code == 403
    assert r_403.get_json()["code"] == "INSUFFICIENT_SCOPE"

    headers = auth_headers(["players:sync"])

    # Wrong Content-Type -> 415
    r_415 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs", data="region=vn2", content_type="text/plain", headers=headers
    )
    assert r_415.status_code == 415
    assert r_415.mimetype == "application/problem+json"

    # Malformed JSON -> 400
    r_400 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs", data="{broken", content_type="application/json", headers=headers
    )
    assert r_400.status_code == 400
    assert r_400.get_json()["code"] == "MALFORMED_JSON"

    # Non-object JSON -> 400
    r_arr = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs", data="[1,2]", content_type="application/json", headers=headers
    )
    assert r_arr.status_code == 400
    assert r_arr.get_json()["code"] == "MALFORMED_JSON"

    # Schema validation failure -> 422 with field-level errors
    r_422 = client.post(
        f"/api/v1/players/{seeded_db}/sync-jobs",
        json={"region": "invalid_region", "count": 999, "extraField": True},
        headers=headers,
    )
    assert r_422.status_code == 422
    err_422 = r_422.get_json()
    assert err_422["code"] == "VALIDATION_FAILED"
    assert len(err_422["errors"]) >= 3

    # 404 route & 405 method not allowed -> RFC 9457
    r_not_found = client.get("/api/v1/does-not-exist")
    assert r_not_found.status_code == 404
    assert r_not_found.mimetype == "application/problem+json"

    r_405 = client.delete("/api/v1/health")
    assert r_405.status_code == 405
    assert r_405.mimetype == "application/problem+json"
    assert "GET" in r_405.headers["Allow"]


def test_unhandled_500_returns_rfc9457_without_stack_trace(app, client):
    @app.get("/api/v1/_boom")
    def _boom():
        raise RuntimeError("secret-db-password-leak")

    app.config["PROPAGATE_EXCEPTIONS"] = False
    r_500 = client.get("/api/v1/_boom")
    assert r_500.status_code == 500
    assert r_500.mimetype == "application/problem+json"
    text = r_500.get_data(as_text=True)
    assert "secret-db-password-leak" not in text
    assert "Traceback" not in text
    assert r_500.get_json()["traceId"]


def test_sqlalchemy_models_and_cascade_delete(app):
    with app.app_context():
        match = Match(
            match_id="VN2_CASCADE_1",
            region="vn2",
            queue_id=420,
            game_creation=1763700000000,
            game_duration=1800,
            patch_version="16.23",
            winning_team_id=100,
            teams_jsonb=[{"teamId": 100, "win": True}],
        )
        participant = MatchParticipant(
            match_id="VN2_CASCADE_1",
            puuid=TEST_PUUID,
            riot_id_name="Player1",
            riot_id_tagline="VN2",
            team_id=100,
            team_position="TOP",
            champion_id=266,
            win=True,
            kills=5,
            deaths=2,
            assists=7,
            cs_total=220,
            gold_earned=13000,
            damage_to_champs=21000,
            vision_score=22,
            items_jsonb=[3078],
            runes_jsonb={"keystoneId": 8010},
            spells_jsonb=[4, 12],
            game_creation=1763700000000,
        )
        timeline = MatchTimeline(
            match_id="VN2_CASCADE_1",
            interval_ms=60000,
            frames_jsonb=[{"timestamp": 0}],
            events_jsonb=[{"type": "CHAMPION_KILL"}],
        )
        asset = StaticAsset(
            patch_version="16.23.1",
            lang="vi_VN",
            champions_jsonb={"157": {"name": "Yasuo"}},
            items_jsonb={"3153": {"name": "Blade of the Ruined King"}},
            runes_jsonb={"8008": {"name": "Lethal Tempo"}},
            spells_jsonb={"4": {"name": "Flash"}},
        )
        db.session.add_all([match, participant, timeline, asset])
        db.session.commit()

        loaded = db.session.get(Match, "VN2_CASCADE_1")
        assert loaded is not None
        assert len(loaded.participants) == 1
        assert loaded.timeline is not None
        assert db.session.get(StaticAsset, ("16.23.1", "vi_VN")) is not None

        db.session.delete(loaded)
        db.session.commit()

        assert db.session.get(MatchParticipant, ("VN2_CASCADE_1", TEST_PUUID)) is None
        assert db.session.get(MatchTimeline, "VN2_CASCADE_1") is None
