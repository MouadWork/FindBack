"""FastAPI application factory.

There is deliberately no module-level ``app``: settings must be validated before
an app exists. Run with ``uvicorn --factory findback_backend.main:create_app``
(uvicorn is added in a later phase).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.telemetry import TelemetryConfig

from findback_backend.api.actor import ActorVerifier, RejectAllVerifier
from findback_backend.api.container import ServiceContainer, Services
from findback_backend.api.errors import install_error_handlers
from findback_backend.api.middleware import (
    BodyLimitMiddleware,
    OriginGuardMiddleware,
    RequestContextMiddleware,
)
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


def create_app(
    settings: Settings | None = None,
    *,
    verifier: ActorVerifier | None = None,
    services: Services | None = None,
) -> FastAPI:
    """Build the backend app for a validated configuration.

    ``verifier`` defaults to ``RejectAllVerifier``: until sign-in arrives (Phase 6)
    no bearer token is accepted in any environment. Tests pass their own verifier.
    ``services`` defaults to a lazy ``ServiceContainer`` (no Firestore connection
    until a request needs one), which the app owns and closes on shutdown. Services
    passed in stay owned by the caller and are never closed by the app. CORS is
    deliberately not configured (section 5.3).
    """
    resolved = settings if settings is not None else load_settings()
    docs_enabled = resolved.api_docs_enabled
    owned: ServiceContainer | None = None
    container: Services
    if services is None:
        owned = ServiceContainer(resolved)
        container = owned
    else:
        container = services

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if owned is not None:
            owned.close()

    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        docs_url=DOCS_PATH if docs_enabled else None,
        redoc_url=None,
        openapi_url=OPENAPI_PATH if docs_enabled else None,
        swagger_ui_oauth2_redirect_url=None,
        telemetry=TelemetryConfig(**TELEMETRY_DISABLED),
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.api_prefix = API_PREFIX
    app.state.verifier = verifier if verifier is not None else RejectAllVerifier()
    app.state.services = container
    install_error_handlers(app)
    # Added innermost first: RequestContextMiddleware ends up outermost.
    app.add_middleware(BodyLimitMiddleware, api_prefix=API_PREFIX)
    app.add_middleware(OriginGuardMiddleware, allowed_origins=resolved.allowed_origins)
    app.add_middleware(RequestContextMiddleware)
    mount_routers(app, ROUTER_SPECS, resolved.env)
    return app
