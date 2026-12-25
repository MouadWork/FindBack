"""Development sign-in (architecture section 5.5). Mounted in ``dev`` and ``test`` only.

``GET /auth/dev/login`` shows a minimal form (display name and email). The form POST
builds an unsigned fake Google ID token (``auth.dev_identity``) and runs the same
production steps 4 to 8 as Google sign-in (``auth.sessions.SessionIssuer``): the
emulator's ``signInWithIdp``, ``verify_id_token(check_revoked=True)``, the five-minute
``auth_time`` check, ``create_session_cookie``, ``Set-Cookie`` and a 303 redirect to
the fixed frontend URL.

* Origin: the form posts from the backend's own origin, which the Origin guard allows
  for this one path in dev/test only (P6-7). Any other ``Origin``/``Referer`` is
  refused with 403 before this code runs.
* Referrer: every response carries ``Referrer-Policy: no-referrer``. Under that policy
  browsers post this form with ``Origin: null``, which the guard rightly refuses. The
  page therefore sets ``<meta name="referrer" content="same-origin">`` for itself only,
  so the browser sends the backend's real origin. Cross-origin requests from the page
  still carry no referrer, and the header and the guard are unchanged.
* Redirect: the page's CSP allows ``form-action`` to the backend itself and to the
  configured frontend origin. Browsers apply ``form-action`` to the redirect that
  follows a form post too, so ``'self'`` alone would block the 303 back to Streamlit
  (found in a real Chrome run on 2026-12-17: the session was set, but the tab stayed
  on this page). The frontend origin is validated as ``scheme://host[:port]``.
* A refused sign-in redirects to ``<frontend>/?signin=failed`` (P6-8); an Auth outage
  is ``503 temporarily_unavailable`` (P6-9). No Firebase detail reaches the browser.
* The form body is parsed by hand (``application/x-www-form-urlencoded``, exactly the
  two fields), so no multipart dependency is needed.
"""

import html
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.auth_pages import LOGIN, form_fields, message, page_csp, render
from findback_backend.api.errors import NOT_FOUND, ApiError
from findback_backend.api.routers.auth import SIGNIN_FAILED_QUERY
from findback_backend.auth.cookies import set_session_cookie
from findback_backend.auth.dev_identity import (
    DevIdentityRefusedError,
    InvalidDevIdentityError,
    ensure_dev_identity_allowed,
    fake_google_id_token,
    parse_dev_identity,
)
from findback_backend.auth.sessions import SessionIssuer, SessionRejectedError
from findback_backend.domain.clock import SystemClock
from findback_backend.settings import Settings

router = APIRouter(prefix="/auth/dev", tags=["auth-dev"], route_class=ApiRoute)

FORM_FIELDS = frozenset({"email", "display_name"})
# One click each, to play both sides of a claim. Their posts come from scripts/seed_demo_data.py,
# which uses the same names and addresses (a test compares them).
DEMO_PEOPLE = (
    ("[Demo] Sara (student)", "sara.demo@example.edu"),
    ("[Demo] Campus help desk", "helpdesk.demo@example.edu"),
)

_BODY = (
    """{error}<form method="post" action="{action}">
<label>Display name <input name="display_name" maxlength="80" required autocomplete="name" """
    """placeholder="Amine B." value="{name}"></label>
<label>Email <input name="email" type="email" maxlength="254" required """
    """autocomplete="email" placeholder="you@example.edu" value="{email}"></label>
<button type="submit">"""
    + LOGIN
    + """<span>Sign in</span></button>
</form>
<p class="or">or continue as</p>
"""
)
_PERSON = """<form class="person" method="post" action="{action}">
<input type="hidden" name="display_name" value="{name}">
<input type="hidden" name="email" value="{email}">
<button type="submit">{label}</button>
</form>
"""


def _demo_people(action: str) -> str:
    return "".join(
        _PERSON.format(
            action=action,
            name=html.escape(name, quote=True),
            email=html.escape(email, quote=True),
            label=html.escape(name.removeprefix("[Demo] ")),
        )
        for name, email in DEMO_PEOPLE
    )


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _issuer(request: Request) -> SessionIssuer:
    issuer: SessionIssuer = request.app.state.session_issuer
    return issuer


SettingsDep = Annotated[Settings, Depends(_settings)]
IssuerDep = Annotated[SessionIssuer, Depends(_issuer)]


def _allowed(settings: Settings) -> None:
    try:
        ensure_dev_identity_allowed(settings)
    except DevIdentityRefusedError:
        raise ApiError(NOT_FOUND) from None


def _page(
    request: Request, *, status: int = 200, error: str = "", name: str = "", email: str = ""
) -> HTMLResponse:
    home = _settings(request).effective_frontend_origin
    action = html.escape(request.url.path, quote=True)
    body = render(
        title="Sign in · FindBack (development)",
        heading="Welcome back",
        lead="Sign in to report items, send claims and chat with finders.",
        body=_BODY.format(
            action=action,
            error=message(error),
            name=html.escape(name, quote=True),
            email=html.escape(email, quote=True),
        )
        + _demo_people(action),
        home=home + "/",
    )
    return HTMLResponse(
        body, status_code=status, headers={"Content-Security-Policy": page_csp(home)}
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, settings: SettingsDep) -> HTMLResponse:
    _allowed(settings)
    return _page(request)


@router.post("/login", response_class=HTMLResponse, status_code=303)
async def login(request: Request, settings: SettingsDep, issuer: IssuerDep) -> Response:
    _allowed(settings)
    fields = await form_fields(request, FORM_FIELDS)
    try:
        identity = parse_dev_identity(fields["email"], fields["display_name"])
    except InvalidDevIdentityError as exc:
        return _page(
            request,
            status=400,
            error=str(exc),
            name=fields["display_name"],
            email=fields["email"],
        )
    frontend = settings.effective_frontend_origin
    token = fake_google_id_token(settings, identity, SystemClock())  # re-checks _allowed
    try:
        issued = await run_in_threadpool(issuer.sign_in_with_google, token)
    except SessionRejectedError:
        return RedirectResponse(f"{frontend}/{SIGNIN_FAILED_QUERY}", status_code=303)
    # AuthUnavailableError propagates: 503 temporarily_unavailable (P6-9).
    response = RedirectResponse(f"{frontend}/", status_code=303)
    set_session_cookie(response, settings, issued.cookie)
    return response
