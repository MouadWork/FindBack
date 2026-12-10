"""FastAPI application factory.

There is deliberately no module-level ``app``: settings must be validated before
an app exists. Run with ``uvicorn --factory findback_backend.main:create_app``
(uvicorn is added in a later phase).
"""

from fastapi import FastAPI
from fastapi.telemetry import TelemetryConfig

from findback_backend.api.registry import API_PREFIX, ROUTER_SPECS, mount_routers
from findback_backend.settings import Settings, load_settings

APP_TITLE = "FindBack API"
APP_VERSION = "0.1.0"
DOCS_PATH = "/api/docs"
OPENAPI_PATH = "/api/openapi.json"

# FastAPI's built-in OpenTelemetry support is switched off completely. An explicit
# value overrides FASTAPI_OTEL_AUTO_CONFIGURE, so environment variables cannot turn
# on exporters. See tests/architecture/test_no_telemetry.py.
TELEMETRY_DISABLED: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the backend app for a validated configuration."""
    resolved = settings if settings is not None else load_settings()
    docs_enabled = resolved.api_docs_enabled
    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        docs_url=DOCS_PATH if docs_enabled else None,
        redoc_url=None,
        openapi_url=OPENAPI_PATH if docs_enabled else None,
        swagger_ui_oauth2_redirect_url=None,
        telemetry=TelemetryConfig(**TELEMETRY_DISABLED),
    )
    app.state.settings = resolved
    app.state.api_prefix = API_PREFIX
    mount_routers(app, ROUTER_SPECS, resolved.env)
    return app
