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


# The page's look follows the Streamlit design system (``findback_frontend.ui.theme``):
# same palette, radii, shadows and system fonts. Everything is inline (CSS and SVG)
# because the CSP allows no other source; there is no script and no image request.
_STYLE = """
:root{--ink:#0b1220;--ink2:#1e293b;--muted:#5b6678;--line:#d3dbe7;--bg:#f5f7fb;
--navy:#0c1a3a;--primary:#2f5bea;--primary-dark:#2347c4;--soft:#eef2ff;--danger:#c23049;
--danger-soft:#fdecef;--warn:#9a5b00;--warn-soft:#fff4e0;--ring:0 0 0 3px rgba(47,91,234,.22)}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{font-family:"Segoe UI",Inter,system-ui,-apple-system,Roboto,"Helvetica Neue",Arial,
sans-serif;color:var(--ink);background:var(--bg);display:grid;
grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);min-height:100vh}
.side{position:relative;overflow:hidden;color:#fff;padding:3rem 3.4rem;display:flex;
flex-direction:column;justify-content:space-between;
background:radial-gradient(80% 70% at 100% 0%,rgba(122,162,255,.45) 0%,transparent 60%),
linear-gradient(140deg,#0c1a3a 0%,#15306b 60%,#2347c4 125%)}
.side::after{content:"";position:absolute;right:-90px;bottom:-110px;width:340px;height:340px;
border-radius:50%;border:48px solid rgba(255,255,255,.06)}
.brand{display:flex;align-items:center;gap:.8rem;color:inherit;text-decoration:none}
.logo{width:44px;height:44px;border-radius:13px;display:grid;place-items:center;flex:none;
background:linear-gradient(135deg,#7aa2ff 0%,#2f5bea 60%,#2347c4 100%);
box-shadow:0 8px 20px -8px rgba(122,162,255,.8)}
.logo svg{width:22px;height:22px}
.name{font-weight:800;font-size:1.25rem;letter-spacing:-.01em;line-height:1.1}
.tag{color:#93a3c0;font-size:.78rem}
.pitch h2{font-size:2.1rem;line-height:1.15;letter-spacing:-.03em;margin:0 0 .8rem;
font-weight:800;max-width:26rem}
.pitch p{color:#d9e3f7;margin:0 0 1.6rem;max-width:28rem;line-height:1.55}
.points{list-style:none;margin:0;padding:0;display:grid;gap:.7rem;position:relative;z-index:1}
.points li{display:flex;gap:.7rem;align-items:flex-start;color:#e5ecfa;font-size:.95rem}
.points svg{width:20px;height:20px;flex:none;margin-top:.1rem;color:#a9c2ff}
.small{color:#93a3c0;font-size:.8rem;position:relative;z-index:1}
main{display:grid;place-items:center;padding:2.5rem 1.5rem}
.card{width:100%;max-width:27rem;background:#fff;border:1px solid #e3e8f0;border-radius:22px;
padding:2.3rem 2.2rem 2rem;box-shadow:0 2px 6px rgba(12,26,58,.05),
0 22px 40px -18px rgba(12,26,58,.3);animation:rise .38s cubic-bezier(.2,.7,.2,1) both}
@keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.mobile-brand{display:none;margin-bottom:1.4rem;color:var(--ink)}
.mobile-brand .tag{color:var(--muted)}
.dev{display:inline-flex;align-items:center;gap:.4rem;font-size:.72rem;font-weight:700;
letter-spacing:.08em;text-transform:uppercase;color:var(--warn);background:var(--warn-soft);
border:1px solid #f3d9a8;border-radius:999px;padding:.28rem .7rem;margin-bottom:1.1rem}
.dev svg{width:14px;height:14px}
h1{font-size:1.85rem;letter-spacing:-.02em;margin:0 0 .4rem;font-weight:800}
.lead{color:var(--muted);margin:0 0 1.5rem;line-height:1.5}
label{display:block;font-weight:600;font-size:.86rem;color:var(--ink2);margin:0 0 1.05rem}
input{display:block;width:100%;margin-top:.4rem;font:inherit;font-size:.98rem;color:var(--ink);
padding:.72rem .85rem;border:1.5px solid var(--line);border-radius:10px;background:#fff;
transition:border-color .15s,box-shadow .15s}
input:hover{border-color:#b8c3d6}
input:focus{outline:none;border-color:var(--primary);box-shadow:var(--ring)}
button{width:100%;display:flex;align-items:center;justify-content:center;gap:.5rem;
margin-top:.4rem;font:inherit;font-weight:700;font-size:1rem;color:#fff;cursor:pointer;
padding:.8rem 1rem;border-radius:10px;border:1px solid var(--primary-dark);
background:linear-gradient(180deg,#3a66f0 0%,#2f5bea 55%,#2347c4 100%);
box-shadow:0 1px 0 rgba(255,255,255,.18) inset,0 10px 20px -10px rgba(47,91,234,.85);
transition:transform .12s,box-shadow .15s,filter .15s}
button:hover{filter:brightness(1.06)}
button:active{transform:translateY(1px) scale(.995)}
button:focus-visible{outline:none;box-shadow:var(--ring)}
button svg{width:18px;height:18px}
.error{display:flex;gap:.6rem;align-items:flex-start;color:var(--danger);
background:var(--danger-soft);border:1px solid #f5c2cc;border-radius:12px;
padding:.75rem .9rem;margin:0 0 1.2rem;font-size:.92rem;font-weight:600}
.error svg{width:18px;height:18px;flex:none;margin-top:.05rem}
.hint{color:var(--muted);font-size:.84rem;line-height:1.5;margin:1.3rem 0 0;padding-top:1.1rem;
border-top:1px solid #e3e8f0}
.back{display:inline-flex;align-items:center;gap:.35rem;margin-top:1.1rem;font-size:.88rem;
font-weight:600;color:var(--primary);text-decoration:none}
.back:hover{text-decoration:underline}
.back svg{width:16px;height:16px}
@media (max-width:860px){body{grid-template-columns:1fr}.side{display:none}
.mobile-brand{display:flex}main{align-items:start;padding:2rem 1rem}}
@media (max-width:420px){.card{padding:1.7rem 1.3rem 1.5rem;border-radius:18px}
h1{font-size:1.55rem}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""


def _icon(paths: str) -> str:
    """An inline line icon (trusted constant markup)."""
    return (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{paths}</svg>'
    )


_LOGO = _icon('<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>').replace(
    'stroke="currentColor"', 'stroke="#fff"'
)
_CHECK = _icon('<path d="M20 6 9 17l-5-5"/>')
_SHIELD = _icon('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>')
_LOGIN = _icon(
    '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="m10 17 5-5-5-5"/>'
    '<path d="M15 12H3"/>'
)
_ALERT = _icon('<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>')
_WRENCH = _icon(
    '<path d="M14.7 6.3a4 4 0 0 0 5 5L22 14l-8 8-2.3-2.3a4 4 0 0 0-5-5L2 10l8-8 2.3 2.3Z"/>'
)
_ARROW = _icon('<path d="M19 12H5M12 19l-7-7 7-7"/>')

_PAGE = (
    """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="referrer" content="same-origin">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in · FindBack (development)</title>
<style>"""
    + _STYLE.replace("{", "{{").replace("}", "}}")
    + """</style>
</head>
<body>
<aside class="side">
<a class="brand" href="{home}"><span class="logo">"""
    + _LOGO
    + """</span><span><span class="name">FindBack</span><br>
<span class="tag">Campus lost &amp; found</span></span></a>
<div class="pitch">
<h2>Lost something on campus? Let&rsquo;s get it back.</h2>
<p>Report lost and found items, compare details and talk safely with the finder.</p>
<ul class="points">
<li>"""
    + _CHECK
    + """<span>Private details stay hidden from other people.</span></li>
<li>"""
    + _CHECK
    + """<span>Owners prove an item is theirs before any hand-over.</span></li>
<li>"""
    + _SHIELD
    + """<span>Photos are reviewed before anyone sees them.</span></li>
</ul>
</div>
<div class="small">&copy; FindBack</div>
</aside>
<main>
<div class="card">
<a class="brand mobile-brand" href="{home}"><span class="logo">"""
    + _LOGO
    + """</span><span><span class="name">FindBack</span><br>
<span class="tag">Campus lost &amp; found</span></span></a>
<div class="dev">"""
    + _WRENCH
    + """Development sign-in &middot; Firebase emulator</div>
<h1>Welcome back</h1>
<p class="lead">Sign in to report items, send claims and chat with finders.</p>
{error}<form method="post" action="{action}">
<label>Display name <input name="display_name" maxlength="80" required autocomplete="name" """
    """placeholder="Amine B." value="{name}"></label>
<label>Email <input name="email" type="email" maxlength="254" required """
    """autocomplete="email" placeholder="you@example.edu" value="{email}"></label>
<button type="submit">"""
    + _LOGIN
    + """<span>Sign in</span></button>
</form>
<p class="hint">Emulator only. No password: pick any identity. This creates a local test
account. The published app uses Google sign-in.</p>
<a class="back" href="{home}">"""
    + _ARROW
    + """Back to FindBack</a>
</div>
</main>
</body>
</html>
"""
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
    body = _PAGE.format(
        action=html.escape(request.url.path, quote=True),
        error=(
            f'<p class="error" role="alert">{_ALERT}<span>{html.escape(error)}</span></p>\n'
            if error
            else ""
        ),
        home=html.escape(_settings(request).effective_frontend_origin + "/", quote=True),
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
