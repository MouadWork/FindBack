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
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.errors import INVALID_REQUEST, NOT_FOUND, ApiError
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

FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"
FORM_FIELDS = frozenset({"email", "display_name"})


def page_csp(frontend_origin: str) -> str:
    """The form page's CSP: the post goes to 'self', its 303 to the frontend origin."""
    return (
        f"default-src 'none'; style-src 'unsafe-inline'; form-action 'self' {frontend_origin}; "
        "frame-ancestors 'none'; base-uri 'none'"
    )


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="referrer" content="same-origin">
<title>FindBack dev sign-in</title>
<style>body{{font-family:sans-serif;max-width:28rem;margin:3rem auto}}
label{{display:block;margin-top:1rem}}input{{width:100%}}.error{{color:#b00020}}</style>
</head>
<body>
<h1>FindBack dev sign-in</h1>
<p>Emulator only. No password: pick any identity.</p>
{error}<form method="post" action="{action}">
<label>Display name <input name="display_name" maxlength="80" required value="{name}"></label>
<label>Email <input name="email" type="email" maxlength="254" required value="{email}"></label>
<p><button type="submit">Sign in</button></p>
</form>
</body>
</html>
"""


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
    body = _PAGE.format(
        action=html.escape(request.url.path, quote=True),
        error=f'<p class="error" role="alert">{html.escape(error)}</p>\n' if error else "",
        name=html.escape(name, quote=True),
        email=html.escape(email, quote=True),
    )
    csp = page_csp(_settings(request).effective_frontend_origin)
    return HTMLResponse(body, status_code=status, headers={"Content-Security-Policy": csp})


def _form_fields(request_body: bytes) -> dict[str, str] | None:
    try:
        text = request_body.decode("utf-8")
        parsed = parse_qs(text, keep_blank_values=True, strict_parsing=True, max_num_fields=4)
    except (UnicodeDecodeError, ValueError):
        return None
    if set(parsed) != FORM_FIELDS or any(len(values) != 1 for values in parsed.values()):
        return None
    return {name: values[0] for name, values in parsed.items()}


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, settings: SettingsDep) -> HTMLResponse:
    _allowed(settings)
    return _page(request)


@router.post("/login", response_class=HTMLResponse, status_code=303)
async def login(request: Request, settings: SettingsDep, issuer: IssuerDep) -> Response:
    _allowed(settings)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != FORM_CONTENT_TYPE:
        raise ApiError(INVALID_REQUEST)
    fields = _form_fields(await request.body())
    if fields is None:
        raise ApiError(INVALID_REQUEST)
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
