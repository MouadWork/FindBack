"""Google sign-in and logout (architecture sections 5.1 and 5.4). Mounted everywhere.

Google sign-in (D7-6):

``GET /auth/google/start`` creates ``state``, ``nonce`` and a PKCE verifier, seals them
in the signed ``findback_oauth`` cookie and redirects (303) to Google. It changes no
server state.

``GET /auth/google/callback`` opens that cookie, compares ``state`` in constant time,
exchanges the code with the PKCE verifier and verifies the Google ID token (signature,
audience, issuer, expiry, then ``nonce`` in constant time). The token then goes
through the same steps 4 to 8 as the dev login (``SessionIssuer``): ``signInWithIdp``,
``verify_id_token(check_revoked=True)``, the five-minute ``auth_time`` check,
``create_session_cookie``, ``Set-Cookie`` and a 303 redirect to the fixed frontend URL.

* The state cookie is deleted on **every** callback answer, so it is single-use (D7-5).
* Any refusal, including a stale ``auth_time`` (D7-3), redirects to
  ``<frontend>/?signin=failed`` (P6-8). Nothing from Google or Firebase is passed on.
* An outage of Google or Firebase answers ``503 temporarily_unavailable`` with
  ``Retry-After`` (P6-9, D7-4).
* Without a Google OAuth client (dev), both routes answer ``503 oauth_unavailable``.
* Both are GETs: login-CSRF is blocked by ``state``, PKCE and ``nonce`` (section 5.3),
  and the redirect targets are fixed by configuration (no ``next=`` parameter).

Logout (section 5.4, decisions D8-1 to D8-8):

* ``POST /auth/logout`` (signed in; the usual write checks apply) first revokes every
  session of the user on every device (A1), and only then returns a single-use
  ticket, valid for 60 s. A Firebase outage is 503 and no ticket is issued.
* ``GET /auth/logout/complete?ticket=...`` is a browser navigation. Its ``Origin`` and
  ``Referer`` must be on the allowlist when present (checked by the middleware, D8-3).
  A valid, unused ticket is recorded in Firestore (create-only, so it works once),
  the session cookie is cleared and the browser goes to the frontend. Any refused
  ticket redirects to ``?signout=failed`` and leaves the cookie alone (D8-2).
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_backend.api.errors import (
    OAUTH_UNAVAILABLE,
    RETRY_AFTER_SECONDS,
    TEMPORARILY_UNAVAILABLE,
    ApiError,
    error_response,
    request_id_of,
)
from findback_backend.auth.cookies import (
    OAUTH_COOKIE_NAME,
    clear_oauth_cookie,
    clear_session_cookie,
    set_oauth_cookie,
    set_session_cookie,
)
from findback_backend.auth.google_oauth import (
    MAX_CALLBACK_VALUE_CHARS,
    GoogleOAuthClient,
    GoogleSignInRejectedError,
    OAuthStart,
    google_id_token_for,
    new_oauth_start,
    open_oauth_start,
    same_secret,
    seal_oauth_start,
)
from findback_backend.auth.logout_tickets import (
    InvalidLogoutTicketError,
    issue_logout_ticket,
    open_logout_ticket,
)
from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionIssuer,
    SessionRejectedError,
)
from findback_backend.security.tokens import TokenSigner
from findback_backend.settings import Settings
from findback_contracts.auth import LogoutResponse

logger = logging.getLogger("findback.api.auth")

router = APIRouter(prefix="/auth", tags=["auth"], route_class=ApiRoute)

SIGNIN_FAILED_QUERY = "?signin=failed"
SIGNOUT_FAILED_QUERY = "?signout=failed"  # D8-2
LOGOUT_COMPLETE_PATH = "/auth/logout/complete"
CALLBACK_PARAMETERS = ("state", "code", "error")


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _issuer(request: Request) -> SessionIssuer:
    issuer: SessionIssuer = request.app.state.session_issuer
    return issuer


def _signer(request: Request) -> TokenSigner:
    signer: TokenSigner = request.app.state.token_signer
    return signer


def _google(request: Request) -> GoogleOAuthClient:
    google: GoogleOAuthClient | None = request.app.state.google_oauth
    if google is None:
        raise ApiError(OAUTH_UNAVAILABLE)
    return google


SettingsDep = Annotated[Settings, Depends(_settings)]
IssuerDep = Annotated[SessionIssuer, Depends(_issuer)]
SignerDep = Annotated[TokenSigner, Depends(_signer)]
GoogleDep = Annotated[GoogleOAuthClient, Depends(_google)]


@router.get("/google/start", status_code=303)
def google_start(settings: SettingsDep, signer: SignerDep, google: GoogleDep) -> Response:
    start = new_oauth_start()
    url = google.authorization_url(
        state=start.state, nonce=start.nonce, code_challenge=start.code_challenge
    )
    response = RedirectResponse(url, status_code=303)
    set_oauth_cookie(response, settings, seal_oauth_start(signer, start))
    return response


def _callback_code(request: Request, start: OAuthStart) -> str:
    """The authorization code, once ``state`` matches. Refuses anything unexpected."""
    params = request.query_params
    if any(len(params.getlist(name)) > 1 for name in CALLBACK_PARAMETERS):
        raise GoogleSignInRejectedError("repeated callback parameter")
    if "error" in params:  # for example access_denied: the user cancelled
        raise GoogleSignInRejectedError("google answered with an error")
    if not same_secret(start.state, params.get("state")):
        raise GoogleSignInRejectedError("state mismatch")
    code = params.get("code")
    if (
        not code
        or not code.isascii()
        or not code.isprintable()
        or len(code) > MAX_CALLBACK_VALUE_CHARS
    ):
        raise GoogleSignInRejectedError("no usable code")
    return code


@router.get("/google/callback", status_code=303)
async def google_callback(
    request: Request,
    settings: SettingsDep,
    signer: SignerDep,
    issuer: IssuerDep,
    google: GoogleDep,
) -> Response:
    frontend = settings.effective_frontend_origin
    request_id = request_id_of(request)
    response: Response
    try:
        start = open_oauth_start(signer, request.cookies.get(OAUTH_COOKIE_NAME))
        code = _callback_code(request, start)
        google_token = await run_in_threadpool(google_id_token_for, google, start, code)
        issued = await run_in_threadpool(issuer.sign_in_with_google, google_token)
    except GoogleSignInRejectedError as exc:
        logger.info("request %s: google sign-in refused (%s)", request_id, exc)
        response = RedirectResponse(f"{frontend}/{SIGNIN_FAILED_QUERY}", status_code=303)
    except SessionRejectedError as exc:
        logger.info("request %s: firebase sign-in refused (%s)", request_id, type(exc).__name__)
        response = RedirectResponse(f"{frontend}/{SIGNIN_FAILED_QUERY}", status_code=303)
    except AuthUnavailableError as exc:
        logger.warning("request %s unavailable: sign-in (%s)", request_id, exc)
        response = error_response(
            TEMPORARILY_UNAVAILABLE, request_id, {"Retry-After": RETRY_AFTER_SECONDS}
        )
    else:
        response = RedirectResponse(f"{frontend}/", status_code=303)
        set_session_cookie(response, settings, issued.cookie)
    clear_oauth_cookie(response, settings)  # single use, whatever the outcome (D7-5)
    return response


@router.post("/logout", response_model=LogoutResponse)
async def logout(actor: CurrentActor, signer: SignerDep, issuer: IssuerDep) -> LogoutResponse:
    # Revocation first: no ticket exists unless every session is already revoked.
    await run_in_threadpool(issuer.revoke_sessions, actor.uid)
    return LogoutResponse(ticket=issue_logout_ticket(signer, actor.uid))


@router.get("/logout/complete", status_code=303)
async def logout_complete(
    request: Request, settings: SettingsDep, signer: SignerDep, services: ServicesDep
) -> Response:
    frontend = settings.effective_frontend_origin
    try:
        values = request.query_params.getlist("ticket")
        if len(values) != 1:
            raise InvalidLogoutTicketError("ticket parameter")
        ticket = open_logout_ticket(signer, values[0])
        first_use = await run_in_threadpool(
            services.auth_tickets.consume, ticket.token_id, ticket.uid, ticket.expires_at
        )
        if not first_use:
            raise InvalidLogoutTicketError("ticket already used")
    except InvalidLogoutTicketError as exc:
        logger.info("request %s: logout refused (%s)", request_id_of(request), exc)
        return RedirectResponse(f"{frontend}/{SIGNOUT_FAILED_QUERY}", status_code=303)
    # Firestore errors propagate: 503 for an outage, through the shared handlers.
    response = RedirectResponse(f"{frontend}/", status_code=303)
    clear_session_cookie(response, settings)
    return response
