from __future__ import annotations

import re
from pathlib import Path

import yaml
from openapi_schema_validator import OAS30Validator
from openapi_spec_validator import validate as validate_openapi_spec
from referencing import Registry
from referencing.jsonschema import DRAFT202012

OPENAPI_PATH = Path(__file__).resolve().parents[2] / "docs" / "openapi.yaml"


def _load_spec() -> dict:
    with OPENAPI_PATH.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _normalize_path_template(path: str) -> str:
    # Normalize parameter names: '/players/<puuid>/matches' or '/players/{puuid}/matches' -> '/players/{}/matches'
    path = re.sub(r"<(?:[^:>]+:)?[^>]+>", "{}", path)
    return re.sub(r"\{[^}]+\}", "{}", path)


def _validate_against_component_schema(spec: dict, schema_name: str, instance: dict) -> None:
    doc_uri = "urn:riftreview:openapi"
    schema = {"$ref": f"{doc_uri}#/components/schemas/{schema_name}"}
    registry = Registry().with_resource(doc_uri, DRAFT202012.create_resource(spec))
    validator = OAS30Validator(schema, registry=registry)
    validator.validate(instance)


def test_openapi_yaml_is_valid_oas303():
    spec = _load_spec()
    assert spec["openapi"] == "3.0.3"
    # Full OpenAPI 3.0.3 structural + $ref validation
    validate_openapi_spec(spec)


def test_served_openapi_yaml_is_valid(client):
    resp = client.get("/api/v1/openapi.yaml")
    assert resp.status_code == 200
    spec = yaml.safe_load(resp.get_data(as_text=True))
    validate_openapi_spec(spec)


def test_all_flask_api_v1_routes_documented_in_openapi(app):
    spec = _load_spec()
    spec_paths = spec["paths"]
    ignored_prefixes = ("/api/v1/openapi.yaml", "/api/v1/docs")

    documented_ops: set[tuple[str, str]] = set()
    for path, methods in spec_paths.items():
        norm_path = _normalize_path_template(path)
        for method in methods:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                documented_ops.add((norm_path, method.upper()))

    missing: list[tuple[str, str]] = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1/"):
            continue
        if any(rule.rule.startswith(prefix) for prefix in ignored_prefixes):
            continue
        norm_path = _normalize_path_template(rule.rule.removeprefix("/api/v1"))
        for method in rule.methods - {"HEAD", "OPTIONS"}:
            if (norm_path, method) not in documented_ops:
                missing.append((rule.rule, method))

    assert not missing, f"Undocumented API routes missing from openapi.yaml: {missing}"


def test_api_responses_match_openapi_schemas(client, auth_headers, seeded_db):
    spec = _load_spec()

    # 1. GET /api/v1/health -> HealthResponse
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    _validate_against_component_schema(spec, "HealthResponse", r_health.get_json())

    # 2. POST /api/v1/oauth/tokens -> TokenResponse
    r_tok = client.post(
        "/api/v1/oauth/tokens",
        json={"grant_type": "client_credentials", "client_id": "demo-client", "client_secret": "demo-secret"},
    )
    assert r_tok.status_code == 200
    _validate_against_component_schema(spec, "TokenResponse", r_tok.get_json())

    # 3. GET /api/v1/players/{puuid}/matches -> MatchListResponse
    r_matches = client.get(f"/api/v1/players/{seeded_db}/matches", headers=auth_headers())
    assert r_matches.status_code == 200
    matches_json = r_matches.get_json()
    _validate_against_component_schema(spec, "MatchListResponse", matches_json)

    # 4. GET /api/v1/matches/{matchId}/review -> MatchReviewResponse
    match_id = matches_json["data"][0]["matchId"]
    r_review = client.get(f"/api/v1/matches/{match_id}/review?focusPuuid={seeded_db}", headers=auth_headers())
    assert r_review.status_code == 200
    _validate_against_component_schema(spec, "MatchReviewResponse", r_review.get_json())

    # 5. 401 RFC 9457 Error -> ProblemDetails
    r_err = client.get(f"/api/v1/players/{seeded_db}/matches")
    assert r_err.status_code == 401
    _validate_against_component_schema(spec, "ProblemDetails", r_err.get_json())
