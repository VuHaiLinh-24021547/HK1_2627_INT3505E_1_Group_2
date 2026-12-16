"""API versioning registry, headers, discovery, and backward/forward compatibility helpers."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from flask import Blueprint, Flask, Response, current_app, g, jsonify, request

from ..exceptions import ApiError

SUPPORTED_API_VERSIONS: tuple[str, ...] = ("v1", "v2")
LATEST_API_VERSION = "v2"
DEFAULT_API_V1_SUNSET = "Wed, 31 Dec 2026 23:59:59 GMT"

_API_VERSION_RE = re.compile(r"^/api/(v\d+)(?:/|$)")

api_meta = Blueprint("api_meta", __name__, url_prefix="/api")


def extract_api_version(path: str) -> str | None:
    """Extract major API version segment (e.g. 'v1', 'v2', 'v3') from a request path."""
    match = _API_VERSION_RE.match(path or "")
    return match.group(1) if match else None


def is_supported_api_path(path: str) -> bool:
    """Return True when path targets a supported versioned API prefix (/api/v1/* or /api/v2/*)."""
    ver = extract_api_version(path)
    return ver in SUPPORTED_API_VERSIONS


def get_request_api_version() -> str:
    """Return active request API version ('v1' or 'v2'), defaulting to 'v1'."""
    ver = extract_api_version(request.path)
    if ver in SUPPORTED_API_VERSIONS:
        return ver
    return "v1"


def get_request_api_prefix() -> str:
    """Return '/api/v1' or '/api/v2' matching the current request."""
    return f"/api/{get_request_api_version()}"


def is_v2_request() -> bool:
    """Return True if the active request targets /api/v2."""
    return get_request_api_version() == "v2"


def record_ignored_fields(fields: list[str] | set[str]) -> None:
    """Record unknown future fields gracefully ignored by v2 forward-compatible parsing."""
    if not fields:
        return
    existing = set(getattr(g, "ignored_fields", None) or ())
    existing.update(str(f) for f in fields)
    g.ignored_fields = sorted(existing)


def check_unsupported_api_version() -> None:
    """Reject unknown future/removed /api/v<N> paths with RFC 9457 version negotiation details."""
    ver = extract_api_version(request.path)
    if ver is None or ver in SUPPORTED_API_VERSIONS:
        return
    raise ApiError(
        404,
        "UNSUPPORTED_API_VERSION",
        (
            f"API version '{ver}' is not supported. "
            f"Supported versions: {', '.join(SUPPORTED_API_VERSIONS)}. "
            f"Latest version is '{LATEST_API_VERSION}'."
        ),
        headers={
            "X-API-Supported-Versions": ", ".join(SUPPORTED_API_VERSIONS),
            "Link": f'</api/{LATEST_API_VERSION}>; rel="latest-version"',
        },
        requestedVersion=ver,
        supportedVersions=list(SUPPORTED_API_VERSIONS),
        latestVersion=LATEST_API_VERSION,
    )


def apply_version_headers(response: Response) -> Response:
    """Attach standard API versioning, deprecation, and forward-compatibility headers."""
    ver = extract_api_version(request.path)
    if ver in SUPPORTED_API_VERSIONS:
        response.headers.setdefault("X-API-Version", ver)
        response.headers.setdefault("X-API-Supported-Versions", ", ".join(SUPPORTED_API_VERSIONS))
        if ver == "v1":
            sunset = str(current_app.config.get("API_V1_SUNSET", DEFAULT_API_V1_SUNSET))
            response.headers.setdefault("Deprecation", "true")
            response.headers.setdefault("Sunset", sunset)
            successor_path = quote(request.path.replace("/api/v1", "/api/v2", 1), safe="/-._~")
            response.headers.setdefault("Link", f'<{successor_path}>; rel="successor-version"')

    ignored = getattr(g, "ignored_fields", None)
    if ignored:
        response.headers["X-API-Ignored-Fields"] = ", ".join(ignored)

    return response


@api_meta.get("/versions")
def list_api_versions() -> tuple[Response, int]:
    """Public API version discovery endpoint."""
    v1_sunset = str(current_app.config.get("API_V1_SUNSET", DEFAULT_API_V1_SUNSET))
    payload: dict[str, Any] = {
        "latestVersion": LATEST_API_VERSION,
        "supportedVersions": list(SUPPORTED_API_VERSIONS),
        "versions": {
            "v1": {
                "version": str(current_app.config.get("API_VERSION", "1.0.0")),
                "status": "deprecated",
                "prefix": "/api/v1",
                "docsUrl": "/api/v1/docs/",
                "openApiUrl": "/api/v1/openapi.yaml",
                "sunset": v1_sunset,
                "compatibility": {
                    "backwardCompatible": True,
                    "strictInputValidation": True,
                },
            },
            "v2": {
                "version": str(current_app.config.get("API_V2_VERSION", "2.0.0")),
                "status": "current",
                "prefix": "/api/v2",
                "docsUrl": "/api/v2/docs/",
                "openApiUrl": "/api/v2/openapi.yaml",
                "sunset": None,
                "compatibility": {
                    "backwardCompatibleWithV1": True,
                    "forwardCompatibleTolerantReader": True,
                },
            },
        },
    }
    resp = jsonify(payload)
    resp.headers["X-API-Supported-Versions"] = ", ".join(SUPPORTED_API_VERSIONS)
    return resp, 200


def register_versioning(app: Flask) -> None:
    """Register the /api/versions discovery blueprint."""
    app.register_blueprint(api_meta)
