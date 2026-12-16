from flask import Blueprint

api_v1 = Blueprint("api_v1", __name__, url_prefix="/api/v1")
api_v2 = Blueprint("api_v2", __name__, url_prefix="/api/v2")


def register_blueprints(app) -> None:
    from . import docs, health, matches, oauth, players, static_catalogs, sync_jobs  # noqa: F401
    from .versioning import register_versioning

    register_versioning(app)
    app.register_blueprint(api_v1)
    app.register_blueprint(api_v2)
    docs.register_swagger_ui(app)
