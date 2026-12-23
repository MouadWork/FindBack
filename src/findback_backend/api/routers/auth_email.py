"""Email and password accounts: register, sign in, recover a password. Mounted everywhere.

Server-rendered pages without scripts, on the backend's own origin. The password goes from
the form to Firebase Authentication (``FirebaseIdentity``) and nowhere else: it is never
stored, logged or shown again, and Streamlit never sees it. A successful sign-in then takes
the same steps as Google sign-in (``SessionIssuer.start``): verified ID token, fresh
``auth_time``, session cookie, 303 to the fixed frontend URL.

* **No account list.** Sign-in answers one text for a wrong password, an unknown address and
  a disabled account. Recovery answers the same text whether or not an account exists.
  Registration cannot hide it completely (an address can be used once), so its refusal
  names both possible reasons.
* **Origin.** Each form posts from the backend's own origin, which the Origin guard allows
  for these paths. Any other origin is refused, which also blocks login CSRF.
* **Limits.** ``PER_EMAIL`` attempts a minute per address and ``EVERYONE`` a minute in total,
  because behind a proxy all visitors share one network address. Firebase has its own.
* Google sign-in is offered only when an OAuth client is configured.
"""

import hashlib
import html
import logging
from collections.abc import Callable
from typing import Annotated, Final, Protocol

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.auth_pages import (
    GOOGLE,
    LOGIN,
    MAIL,
    form_fields,
    message,
    page_csp,
    render,
)
from findback_backend.api.errors import RETRY_AFTER_SECONDS, request_id_of
from findback_backend.api.rate_limit import RateLimiter
from findback_backend.auth.accounts import (
    EMAIL_MAX,
    NAME_MAX,
    PASSWORD_MAX,
    PASSWORD_MIN,
    InvalidAccountError,
    checked_email,
    checked_name,
    checked_new_password,
)
from findback_backend.auth.cookies import set_session_cookie
from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionIssuer,
    SessionRejectedError,
    TooManyAttemptsError,
)
from findback_backend.settings import Settings

logger = logging.getLogger("findback.api.auth")

router = APIRouter(prefix="/auth", tags=["auth-email"], route_class=ApiRoute)

LOGIN_PATH: Final = "/auth/login"
REGISTER_PATH: Final = "/auth/register"
RESET_PATH: Final = "/auth/reset"
EMAIL_PATHS: Final = (LOGIN_PATH, REGISTER_PATH, RESET_PATH)

PER_EMAIL: Final = 5
EVERYONE: Final = 60

SIGN_IN_REFUSED: Final = "The email or the password is not correct."
REGISTER_REFUSED: Final = (
    "This account could not be created. If you already have one with this email, sign in or "
    "reset your password. Otherwise try a stronger password."
)
TOO_MANY: Final = "Too many attempts. Please wait a few minutes and try again."
UNAVAILABLE: Final = "Sign-in is not available right now. Please try again in a few minutes."
RESET_SENT: Final = (
    "If an account uses this address, a link to choose a new password is on its way. "
    "Check your spam folder too."
)
PASSWORDS_DIFFER: Final = "The two passwords are not the same."


class EmailIdentity(Protocol):
    """Firebase Authentication's email accounts (``auth.firebase_identity``)."""

    def sign_in_with_password(self, email: str, password: str) -> str: ...

    def register(self, email: str, password: str, display_name: str) -> str: ...

    def send_verification(self, firebase_id_token: str) -> None: ...

    def send_password_reset(self, email: str) -> None: ...


class EmailLimits:
    """The limits of one app. Addresses are remembered only as hashes, for a minute."""

    def __init__(self) -> None:
        self._per_email = RateLimiter(PER_EMAIL)
        self._everyone = RateLimiter(EVERYONE)

    def allow(self, action: str, email: str) -> bool:
        key = hashlib.sha256(f"{action}:{email}".encode()).hexdigest()
        return self._per_email.wait_ms(key) == 0 and self._everyone.wait_ms("all") == 0


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _issuer(request: Request) -> SessionIssuer:
    issuer: SessionIssuer = request.app.state.session_issuer
    return issuer


def _identity(request: Request) -> EmailIdentity:
    identity: EmailIdentity = request.app.state.email_identity
    return identity


def _limits(request: Request) -> EmailLimits:
    limits: EmailLimits = request.app.state.email_limits
    return limits


SettingsDep = Annotated[Settings, Depends(_settings)]
IssuerDep = Annotated[SessionIssuer, Depends(_issuer)]
IdentityDep = Annotated[EmailIdentity, Depends(_identity)]
LimitsDep = Annotated[EmailLimits, Depends(_limits)]


def _field(label: str, attributes: str, value: str = "", hint: str = "") -> str:
    small = f"<small>{html.escape(hint)}</small>" if hint else ""
    shown = f' value="{html.escape(value, quote=True)}"' if value else ""
    return f"<label>{html.escape(label)} <input {attributes}{shown} required>{small}</label>\n"


def _email_field(value: str) -> str:
    return _field(
        "Email",
        f'name="email" type="email" maxlength="{EMAIL_MAX}" autocomplete="email" '
        'placeholder="you@example.com"',
        value,
    )


def _password_field(label: str, name: str, *, new: bool) -> str:
    kind = "new-password" if new else "current-password"
    least = f' minlength="{PASSWORD_MIN}"' if new else ""
    return _field(
        label,
        f'name="{name}" type="password" maxlength="{PASSWORD_MAX}"{least} autocomplete="{kind}"',
    )


def _form(request: Request, fields: str, icon: str, button: str) -> str:
    action = html.escape(request.url.path, quote=True)
    return (
        f'<form method="post" action="{action}">\n{fields}'
        f'<button type="submit">{icon}<span>{html.escape(button)}</span></button>\n</form>\n'
    )


def _url(request: Request, path: str) -> str:
    return html.escape(f"{request.app.state.api_prefix}{path}", quote=True)


def _google_button(request: Request) -> str:
    if request.app.state.google_oauth is None:
        return ""
    return (
        '<div class="or">or</div>\n'
        f'<a class="google" href="{_url(request, "/auth/google/start")}">{GOOGLE}'
        "Continue with Google</a>\n"
    )


def _respond(
    request: Request, status: int, *, title: str, heading: str, lead: str, body: str
) -> HTMLResponse:
    home = _settings(request).effective_frontend_origin
    headers = {"Content-Security-Policy": page_csp(home)}
    if status in {429, 503}:
        headers["Retry-After"] = str(RETRY_AFTER_SECONDS)
    return HTMLResponse(
        render(title=f"{title} · FindBack", heading=heading, lead=lead, body=body, home=home + "/"),
        status_code=status,
        headers=headers,
    )


def _login(request: Request, status: int = 200, error: str = "", email: str = "") -> HTMLResponse:
    demo = ""
    if _settings(request).dev_routes_enabled:
        demo = (
            '<p class="demo">Trying FindBack on this computer? '
            f'<a href="{_url(request, "/auth/dev/login")}">Use the quick demo sign-in</a>, '
            "which needs no password.</p>\n"
        )
    fields = _email_field(email) + _password_field("Password", "password", new=False)
    return _respond(
        request,
        status,
        title="Sign in",
        heading="Welcome back",
        lead="Sign in to report items, send claims and chat with finders.",
        body=message(error)
        + _form(request, fields, LOGIN, "Sign in")
        + f'<p class="row"><a href="{_url(request, REGISTER_PATH)}">Create an account</a>'
        f'<a href="{_url(request, RESET_PATH)}">Forgot your password?</a></p>\n'
        + _google_button(request)
        + demo,
    )


def _register(
    request: Request, status: int = 200, error: str = "", name: str = "", email: str = ""
) -> HTMLResponse:
    fields = (
        _field(
            "Display name",
            f'name="display_name" maxlength="{NAME_MAX}" autocomplete="nickname" '
            'placeholder="Amine B."',
            name,
            "Shown on your posts and in chats. Your email is never shown.",
        )
        + _email_field(email)
        + _password_field(f"Password (at least {PASSWORD_MIN} characters)", "password", new=True)
        + _password_field("Repeat the password", "password_again", new=True)
    )
    return _respond(
        request,
        status,
        title="Create an account",
        heading="Create your account",
        lead="Free, and it takes a minute. Browsing never needs an account.",
        body=message(error)
        + _form(request, fields, LOGIN, "Create account")
        + f'<p class="row"><span>Already registered? <a href="{_url(request, LOGIN_PATH)}">'
        "Sign in</a></span></p>\n" + _google_button(request),
    )


def _reset(
    request: Request, status: int = 200, error: str = "", sent: bool = False
) -> HTMLResponse:
    return _respond(
        request,
        status,
        title="Reset your password",
        heading="Reset your password",
        lead="Enter your email and we will send you a link to choose a new password.",
        body=message(error)
        + message(RESET_SENT if sent else "", good=True)
        + _form(request, _email_field(""), MAIL, "Send the link")
        + f'<p class="row"><a href="{_url(request, LOGIN_PATH)}">Back to sign in</a></p>\n',
    )


async def _signed_in(
    request: Request,
    settings: Settings,
    issuer: SessionIssuer,
    exchange: Callable[[], str],
    refused: Callable[[int, str], HTMLResponse],
    refusal: str,
) -> Response:
    """Run ``exchange`` (which returns a Firebase ID token), then start the session."""
    try:
        issued = await run_in_threadpool(lambda: issuer.start(exchange()))
    except TooManyAttemptsError:
        return refused(429, TOO_MANY)
    except SessionRejectedError as exc:
        logger.info("request %s: email sign-in refused (%s)", request_id_of(request), exc)
        return refused(400, refusal)
    except AuthUnavailableError as exc:
        logger.warning("request %s unavailable: email sign-in (%s)", request_id_of(request), exc)
        return refused(503, UNAVAILABLE)
    response = RedirectResponse(f"{settings.effective_frontend_origin}/", status_code=303)
    set_session_cookie(response, settings, issued.cookie)
    return response


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> HTMLResponse:
    return _login(request)


@router.post("/login", response_class=HTMLResponse, status_code=303)
async def login(
    request: Request,
    settings: SettingsDep,
    issuer: IssuerDep,
    identity: IdentityDep,
    limits: LimitsDep,
) -> Response:
    fields = await form_fields(request, frozenset({"email", "password"}))
    typed, password = fields["email"], fields["password"]

    def refused(status: int, error: str) -> HTMLResponse:
        return _login(request, status, error, typed[:EMAIL_MAX])

    try:
        email = checked_email(typed)
    except InvalidAccountError as exc:
        return refused(400, str(exc))
    if not 1 <= len(password) <= PASSWORD_MAX:
        return refused(400, SIGN_IN_REFUSED)
    if not limits.allow("login", email):
        return refused(429, TOO_MANY)
    return await _signed_in(
        request,
        settings,
        issuer,
        lambda: identity.sign_in_with_password(email, password),
        refused,
        SIGN_IN_REFUSED,
    )


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request) -> HTMLResponse:
    return _register(request)


@router.post("/register", response_class=HTMLResponse, status_code=303)
async def register(
    request: Request,
    settings: SettingsDep,
    issuer: IssuerDep,
    identity: IdentityDep,
    limits: LimitsDep,
) -> Response:
    names = frozenset({"display_name", "email", "password", "password_again"})
    fields = await form_fields(request, names)

    def refused(status: int, error: str) -> HTMLResponse:
        return _register(
            request, status, error, fields["display_name"][:NAME_MAX], fields["email"][:EMAIL_MAX]
        )

    try:
        name = checked_name(fields["display_name"])
        email = checked_email(fields["email"])
        password = checked_new_password(fields["password"])
        if password != fields["password_again"]:
            raise InvalidAccountError(PASSWORDS_DIFFER)
    except InvalidAccountError as exc:
        return refused(400, str(exc))
    if not limits.allow("register", email):
        return refused(429, TOO_MANY)

    def create() -> str:
        token = identity.register(email, password, name)
        try:
            identity.send_verification(token)
        except (AuthUnavailableError, SessionRejectedError) as exc:
            # The account works all the same; the link can be sent again by Firebase.
            logger.warning("verification email not sent (%s)", type(exc).__name__)
        return token

    return await _signed_in(request, settings, issuer, create, refused, REGISTER_REFUSED)


@router.get("/reset", response_class=HTMLResponse)
def reset_page(request: Request) -> HTMLResponse:
    return _reset(request)


@router.post("/reset", response_class=HTMLResponse)
async def reset(request: Request, identity: IdentityDep, limits: LimitsDep) -> Response:
    fields = await form_fields(request, frozenset({"email"}))
    try:
        email = checked_email(fields["email"])
    except InvalidAccountError as exc:
        return _reset(request, 400, str(exc))
    if not limits.allow("reset", email):
        return _reset(request, 429, TOO_MANY)
    try:
        await run_in_threadpool(identity.send_password_reset, email)
    except TooManyAttemptsError:
        return _reset(request, 429, TOO_MANY)
    except SessionRejectedError:
        pass  # no such account: the same answer as when there is one
    except AuthUnavailableError as exc:
        logger.warning("request %s unavailable: reset (%s)", request_id_of(request), exc)
        return _reset(request, 503, UNAVAILABLE)
    return _reset(request, sent=True)
