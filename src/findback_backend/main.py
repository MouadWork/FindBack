"""FastAPI application factory.

There is deliberately no module-level ``app``: settings must be validated before
an app exists. Run with
``uvicorn --factory findback_backend.main:create_app --no-proxy-headers --workers 1``
(uvicorn is added in a later phase). Both options matter: the rate limits use the direct
peer address, never a forwarded one, and live in one process.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.telemetry import TelemetryConfig

from findback_backend.api.access_log import install_access_log_filter
from findback_backend.api.actor import ActorVerifier
from findback_backend.api.container import ServiceContainer, Services, token_signer_for
from findback_backend.api.errors import install_error_handlers
from findback_backend.api.middleware import (
    BodyLimitMiddleware,
    OriginGuardMiddleware,
    RequestContextMiddleware,
)
from findback_backend.api.rate_limit import WRITE_LIMIT, AiRateLimits, RateLimiter
from findback_backend.api.registry import API_PREFIX, ROUTER_SPECS, mount_routers
from findback_backend.api.routers.auth import LOGOUT_COMPLETE_PATH
from findback_backend.api.routers.auth_email import EMAIL_PATHS, EmailIdentity, EmailLimits
from findback_backend.api.routers.photos import MAX_IMAGE_JOBS
from findback_backend.auth.firebase_identity import FirebaseIdentity
from findback_backend.auth.google_oauth import GoogleOAuthClient, HttpGoogleOAuthClient
from findback_backend.auth.sessions import (
    FirebaseAdminAuth,
    SessionIssuer,
    firebase_admin_auth_for,
    session_verifier_for,
)
from findback_backend.security.tokens import TokenSigner
from findback_backend.settings import Settings, load_settings

APP_TITLE = "FindBack API"
APP_VERSION = "0.1.0"
DOCS_PATH = "/api/docs"
OPENAPI_PATH = "/api/openapi.json"
DEV_LOGIN_PATH = "/auth/dev/login"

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
    session_issuer: SessionIssuer | None = None,
    token_signer: TokenSigner | None = None,
    google_oauth: GoogleOAuthClient | None = None,
    email_identity: EmailIdentity | None = None,
) -> FastAPI:
    """Build the backend app for a validated configuration.

    ``verifier`` defaults to the Firebase session verifier (P6-3) in every environment:
    every bearer token is checked with ``check_revoked=True``; raw ID tokens are also
    accepted in ``test`` only. The app creates its firebase-admin connection on first
    use and closes it on shutdown. A verifier passed in (tests) stays the caller's.
    ``services`` defaults to a lazy ``ServiceContainer`` (no Firestore connection
    until a request needs one), which the app owns and closes on shutdown. Services
    passed in stay owned by the caller and are never closed by the app.
    ``session_issuer`` (sign-in steps 4 to 6) defaults to ``SessionIssuer`` over the
    same firebase-admin connection and ``FirebaseIdentity`` (``signInWithIdp``).
    ``token_signer`` defaults to a ``TokenSigner`` over the configured signing key
    (P6-4; a random per-process key in dev/test when none is set). ``google_oauth``
    defaults to the real Google client when an OAuth client is configured (prod) and
    to none otherwise, so Google sign-in answers ``503 oauth_unavailable`` (D7-6);
    tests pass a fake. ``email_identity`` (email accounts) defaults to ``FirebaseIdentity``.
    CORS is deliberately not configured (section 5.3).
    """
    resolved = settings if settings is not None else load_settings()
    docs_enabled = resolved.api_docs_enabled
    if token_signer is None:
        token_signer = token_signer_for(resolved)
    owned: ServiceContainer | None = None
    container: Services
    if services is None:
        owned = ServiceContainer(resolved, token_signer=token_signer)
        container = owned
    else:
        container = services
    owned_auth: FirebaseAdminAuth | None = None
    if verifier is None or session_issuer is None:
        owned_auth = firebase_admin_auth_for(resolved)  # connects lazily, on first use
        if verifier is None:
            verifier = session_verifier_for(resolved, owned_auth)
        if session_issuer is None:
            session_issuer = SessionIssuer(
                owned_auth,
                FirebaseIdentity.from_settings(resolved),
                ttl_seconds=resolved.session_ttl_seconds,
            )
    if google_oauth is None:
        google_oauth = HttpGoogleOAuthClient.from_settings(resolved)
    # The email sign-in forms post from the backend's own origin; so does the dev login
    # form (P6-7, dev/test only). No other path accepts that origin.
    own_origin = (resolved.effective_backend_public_url,)
    extra_origins = {API_PREFIX + path: own_origin for path in EMAIL_PATHS}
    if resolved.dev_routes_enabled:
        extra_origins[API_PREFIX + DEV_LOGIN_PATH] = own_origin

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if owned is not None:
            owned.close()
        if owned_auth is not None:
            owned_auth.close()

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
    app.state.verifier = verifier
    app.state.session_issuer = session_issuer
    app.state.token_signer = token_signer
    app.state.google_oauth = google_oauth
    app.state.email_identity = email_identity or FirebaseIdentity.from_settings(resolved)
    app.state.email_limits = EmailLimits()
    app.state.services = container
    app.state.image_jobs = asyncio.Semaphore(MAX_IMAGE_JOBS)
    app.state.ai_rate_limits = AiRateLimits()
    app.state.write_rate_limits = RateLimiter(WRITE_LIMIT)
    install_error_handlers(app)
    install_access_log_filter()  # no query string (tickets, OAuth codes) in uvicorn's log
    # Added innermost first: RequestContextMiddleware ends up outermost.
    app.add_middleware(BodyLimitMiddleware, api_prefix=API_PREFIX)
    app.add_middleware(
        OriginGuardMiddleware,
        allowed_origins=resolved.allowed_origins,
        extra_origins=extra_origins,
        # D8-3: the logout-complete navigation is a GET, checked all the same.
        guarded_paths=(API_PREFIX + LOGOUT_COMPLETE_PATH,),
    )
    app.add_middleware(
        RequestContextMiddleware,
        hsts=resolved.effective_backend_public_url.startswith("https://"),
        # The dev-only API docs page loads Swagger UI; every other response gets the CSP.
        csp_exempt_paths=(DOCS_PATH,) if docs_enabled else (),
    )
    mount_routers(app, ROUTER_SPECS, resolved.env)
    return app
