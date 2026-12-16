"""Integration tests for API versioning (/api/v1, /api/v2), backward & forward compatibility."""
from __future__ import annotations

from app.extensions import db
from app.models import Match


def test_api_versions_discovery_endpoint(client):
    resp = client.get("/api/versions")
    assert resp.status_code == 200
    assert resp.headers["X-API-Supported-Versions"] == "v1, v2"
    body = resp.get_json()
    assert body["latestVersion"] == "v2"
    assert body["supportedVersions"] == ["v1", "v2"]
    assert body["versions"]["v1"]["status"] == "deprecated"
    assert body["versions"]["v1"]["sunset"]
    assert body["versions"]["v2"]["status"] == "current"
    assert body["versions"]["v2"]["compatibility"]["backwardCompatibleWithV1"] is True
    assert body["versions"]["v2"]["compatibility"]["forwardCompatibleTolerantReader"] is True


def test_v1_deprecation_headers_and_v2_additive_health(client):
    r_v1 = client.get("/api/v1/health")
    assert r_v1.status_code == 200
    assert r_v1.headers["X-API-Version"] == "v1"
    assert r_v1.headers["X-API-Supported-Versions"] == "v1, v2"
    assert r_v1.headers["Deprecation"] == "true"
    assert "Sunset" in r_v1.headers
    assert r_v1.headers["Link"] == '</api/v2/health>; rel="successor-version"'
    v1_body = r_v1.get_json()
    assert v1_body["version"] == "1.0.0"
    assert "apiVersion" not in v1_body

    r_v2 = client.get("/api/v2/health")
    assert r_v2.status_code == 200
    assert r_v2.headers["X-API-Version"] == "v2"
    assert r_v2.headers["X-API-Supported-Versions"] == "v1, v2"
    assert "Deprecation" not in r_v2.headers
    assert "Sunset" not in r_v2.headers
    v2_body = r_v2.get_json()
    # Backward compatible: every v1 key still exists in v2
    for key in v1_body:
        assert key in v2_body
    # Additive v2 metadata
    assert v2_body["version"] == "2.0.0"
    assert v2_body["apiVersion"] == "v2"
    assert v2_body["supportedVersions"] == ["v1", "v2"]


def test_v2_docs_and_openapi_spec(client):
    r_spec = client.get("/api/v2/openapi.yaml")
    assert r_spec.status_code == 200
    text = r_spec.get_data(as_text=True)
    assert "/api/v2" in text
    assert "version: 2.0.0" in text

    r_docs = client.get("/api/v2/docs/")
    assert r_docs.status_code == 200
    assert "/api/v2/openapi.yaml" in r_docs.get_data(as_text=True)


def test_v1_v2_core_endpoints_backward_compatibility(app, client, auth_headers, seeded_db):
    headers = auth_headers(["players:read", "matches:read", "static:read"])

    r1 = client.get(f"/api/v1/players/{seeded_db}/matches?limit=5", headers=headers)
    r2 = client.get(f"/api/v2/players/{seeded_db}/matches?limit=5", headers=headers)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.get_json() == r2.get_json()

    with app.app_context():
        match = db.session.query(Match).first()
        match_id = match.match_id

    rev1 = client.get(f"/api/v1/matches/{match_id}/review?focusPuuid={seeded_db}", headers=headers)
    rev2 = client.get(f"/api/v2/matches/{match_id}/review?focusPuuid={seeded_db}", headers=headers)
    assert rev1.status_code == 200
    assert rev2.status_code == 200
    assert rev1.get_json()["matchId"] == rev2.get_json()["matchId"]


def test_v2_forward_compatible_tolerant_query_params_vs_v1_strict(client, auth_headers, seeded_db):
    headers = auth_headers(["matches:read"])

    # v1 remains strict (backward compatible with v1 contract)
    r_v1 = client.get(f"/api/v1/players/{seeded_db}/matches?limit=5&futureFlag=1", headers=headers)
    assert r_v1.status_code == 400
    assert r_v1.get_json()["code"] == "UNSUPPORTED_QUERY_PARAMETER"

    # v2 is forward-compatible (tolerant reader): ignores unknown future params & reports them in header
    r_v2 = client.get(
        f"/api/v2/players/{seeded_db}/matches?limit=5&futureFlag=1&nextGenFilter=ranked",
        headers=headers,
    )
    assert r_v2.status_code == 200
    assert r_v2.headers["X-API-Version"] == "v2"
    assert r_v2.headers["X-API-Ignored-Fields"] == "futureFlag, nextGenFilter"

    # Known params are still strictly validated in v2
    r_v2_bad = client.get(f"/api/v2/players/{seeded_db}/matches?limit=999", headers=headers)
    assert r_v2_bad.status_code == 400
    assert r_v2_bad.get_json()["code"] == "INVALID_QUERY_PARAMETER"


def test_v2_sync_job_forward_compatible_body_and_versioned_location(client, auth_headers, seeded_db):
    headers = auth_headers(["players:sync"])

    # v2 tolerates unknown future JSON fields and returns /api/v2/sync-jobs/<id> Location
    r_create = client.post(
        f"/api/v2/players/{seeded_db}/sync-jobs",
        headers=headers,
        json={"count": 5, "futurePriority": "high"},
    )
    assert r_create.status_code == 202
    assert r_create.headers["X-API-Version"] == "v2"
    assert r_create.headers["X-API-Ignored-Fields"] == "futurePriority"
    location = r_create.headers["Location"]
    assert location.startswith("/api/v2/sync-jobs/")

    job_id = r_create.get_json()["jobId"]
    # Readable from both v2 and v1 (cross-version compatibility)
    assert client.get(f"/api/v2/sync-jobs/{job_id}", headers=headers).status_code == 200
    assert client.get(f"/api/v1/sync-jobs/{job_id}", headers=headers).status_code == 200


def test_unsupported_future_api_version_returns_rfc9457_negotiation(client):
    resp = client.get("/api/v3/health")
    assert resp.status_code == 404
    assert resp.mimetype == "application/problem+json"
    assert resp.headers["X-API-Supported-Versions"] == "v1, v2"
    assert resp.headers["Link"] == '</api/v2>; rel="latest-version"'
    body = resp.get_json()
    assert body["code"] == "UNSUPPORTED_API_VERSION"
    assert body["requestedVersion"] == "v3"
    assert body["supportedVersions"] == ["v1", "v2"]
    assert body["latestVersion"] == "v2"


def test_rate_limit_applies_to_v2_endpoints(app, client):
    app.config["RATE_LIMIT_ENABLED"] = True
    app.config["RATE_LIMIT_OAUTH_MAX"] = 1

    payload = {"grant_type": "client_credentials", "client_id": "demo-client", "client_secret": "demo-secret"}
    assert client.post("/api/v2/oauth/tokens", json=payload).status_code == 200
    r_429 = client.post("/api/v2/oauth/tokens", json=payload)
    assert r_429.status_code == 429
    assert r_429.get_json()["code"] == "RATE_LIMIT_EXCEEDED"
    assert client.get("/api/v2/health").status_code == 200
    assert client.get("/api/versions").status_code == 200
