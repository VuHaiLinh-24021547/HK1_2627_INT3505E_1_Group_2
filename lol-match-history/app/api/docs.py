"""OpenAPI specification and interactive Swagger UI endpoints (via flask-swagger-ui)."""
from __future__ import annotations

from flask import Response, redirect, send_file
from flask_swagger_ui import get_swaggerui_blueprint

from ..config import BASE_DIR
from . import api_v1, api_v2
from .errors import ApiError
from .versioning import is_v2_request

OPENAPI_PATH = BASE_DIR / "docs" / "openapi.yaml"
SWAGGER_URL = "/api/v1/docs"
API_URL = "/api/v1/openapi.yaml"
SWAGGER_V2_URL = "/api/v2/docs"
API_V2_URL = "/api/v2/openapi.yaml"


@api_v1.get("/openapi.yaml")
@api_v2.get("/openapi.yaml")
def openapi_spec():
    if not OPENAPI_PATH.exists():
        raise ApiError(404, "SPEC_NOT_FOUND", "openapi.yaml was not found on the server.")
    if is_v2_request():
        raw_yaml = OPENAPI_PATH.read_text(encoding="utf-8")
        v2_yaml = raw_yaml.replace("/api/v1", "/api/v2").replace("version: 1.0.0", "version: 2.0.0", 1)
        resp = Response(v2_yaml, mimetype="application/yaml")
        resp.headers["Cache-Control"] = "no-cache"
        return resp
    resp = send_file(OPENAPI_PATH, mimetype="application/yaml")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


def register_swagger_ui(app) -> None:
    swaggerui_bp = get_swaggerui_blueprint(
        SWAGGER_URL,
        API_URL,
        config={
            "app_name": "RiftReview API v1",
            "deepLinking": True,
            "persistAuthorization": True,
            "displayRequestDuration": True,
            "tryItOutEnabled": True,
        },
        blueprint_name="swagger_ui_v1",
    )
    app.register_blueprint(swaggerui_bp)

    swaggerui_v2_bp = get_swaggerui_blueprint(
        SWAGGER_V2_URL,
        API_V2_URL,
        config={
            "app_name": "RiftReview API v2",
            "deepLinking": True,
            "persistAuthorization": True,
            "displayRequestDuration": True,
            "tryItOutEnabled": True,
        },
        blueprint_name="swagger_ui_v2",
    )
    app.register_blueprint(swaggerui_v2_bp)

    @app.get("/docs")
    def _root_docs_redirect():
        return redirect(f"{SWAGGER_URL}/", code=302)
