"""Cookie attributes per environment (architecture sections 4, 5.1 and 5.4).

Two cookies, both HttpOnly and SameSite=Lax, ``Secure`` only in production:

* the session cookie: ``__Host-findback_session`` in production, ``findback_session``
  elsewhere (this computer only); Path ``/``; never a Domain attribute; Max-Age = the session TTL.
* the OAuth cookie ``findback_oauth``: the signed state/nonce/PKCE token for one
  sign-in attempt; Path ``/api/v1/auth``; Max-Age 10 minutes.

Clearing a cookie repeats the attributes it was set with, because browsers only
replace a cookie with the same name, path and domain, and refuse ``__Host-`` cookies
without ``Secure`` and Path ``/``.

FastAPI never authenticates data endpoints from the ``Cookie`` header (section 5.2);
these helpers only write cookies.
"""

import re
from dataclasses import dataclass

from starlette.responses import Response

from findback_backend.settings import Settings

SESSION_COOKIE_PATH = "/"
OAUTH_COOKIE_NAME = "findback_oauth"
# The auth router's path. Kept literal (not imported from api.registry) so the auth
# package never imports the API layer; a test checks it against API_PREFIX.
OAUTH_COOKIE_PATH = "/api/v1/auth"
OAUTH_COOKIE_MAX_AGE_SECONDS = 10 * 60
HOST_PREFIX = "__Host-"
EXPIRED = "Thu, 01 Jan 1970 00:00:00 GMT"
# Session cookies and signed tokens are base64url segments joined by dots. Anything
# else would need quoting in Set-Cookie, so it is refused rather than escaped.
MAX_COOKIE_VALUE_CHARS = 3800
_COOKIE_VALUE = re.compile(r"[A-Za-z0-9._-]+")


@dataclass(frozen=True)
class CookieSpec:
    name: str
    path: str
    max_age: int
    secure: bool


def session_cookie_spec(settings: Settings) -> CookieSpec:
    spec = CookieSpec(
        name=settings.session_cookie_name,
        path=SESSION_COOKIE_PATH,
        max_age=settings.session_ttl_seconds,
        secure=settings.cookie_secure,
    )
    if spec.name.startswith(HOST_PREFIX) and not spec.secure:
        # Browsers drop a __Host- cookie without Secure: fail loudly instead.
        raise RuntimeError("a __Host- cookie must be Secure")
    return spec


def oauth_cookie_spec(settings: Settings) -> CookieSpec:
    return CookieSpec(
        name=OAUTH_COOKIE_NAME,
        path=OAUTH_COOKIE_PATH,
        max_age=OAUTH_COOKIE_MAX_AGE_SECONDS,
        secure=settings.cookie_secure,
    )


def set_cookie(response: Response, spec: CookieSpec, value: str) -> None:
    if len(value) > MAX_COOKIE_VALUE_CHARS or not _COOKIE_VALUE.fullmatch(value):
        raise ValueError("cookie value is empty, too long or has unsupported characters")
    response.set_cookie(
        spec.name,
        value,
        max_age=spec.max_age,
        path=spec.path,
        secure=spec.secure,
        httponly=True,
        samesite="lax",
    )


def clear_cookie(response: Response, spec: CookieSpec) -> None:
    response.set_cookie(
        spec.name,
        "",
        max_age=0,
        expires=EXPIRED,
        path=spec.path,
        secure=spec.secure,
        httponly=True,
        samesite="lax",
    )


def set_session_cookie(response: Response, settings: Settings, value: str) -> None:
    set_cookie(response, session_cookie_spec(settings), value)


def clear_session_cookie(response: Response, settings: Settings) -> None:
    clear_cookie(response, session_cookie_spec(settings))


def set_oauth_cookie(response: Response, settings: Settings, value: str) -> None:
    set_cookie(response, oauth_cookie_spec(settings), value)


def clear_oauth_cookie(response: Response, settings: Settings) -> None:
    clear_cookie(response, oauth_cookie_spec(settings))
