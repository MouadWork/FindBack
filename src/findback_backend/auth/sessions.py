"""Firebase sessions: verify on every request, create at sign-in (sections 5.1, 5.2, 5.6).

Every bearer token is verified with ``verify_session_cookie(check_revoked=True)``, so a
revoked, disabled or deleted user is refused on the next request (A3). This module is
the only place that imports ``firebase_admin``; ``FirebaseAdminAuth`` is a narrow
adapter behind the ``FirebaseAuth`` port, so tests use a fake.

Outcomes, kept strictly apart:

* the token is not acceptable -> ``SessionRejectedError`` / ``None`` -> 401 (or a
  failed sign-in);
* Firebase Auth cannot answer (network, certificates, credentials, quota, ...) ->
  ``AuthUnavailableError`` -> 503 with ``Retry-After``. An outage is never a 401.

Independent claim checks. In emulator mode firebase-admin checks neither the
signature nor the expiry of a token (``firebase_admin/_token_gen.py``: emulated
tokens are returned as decoded). ``claims_problem`` therefore re-checks ``exp``,
``iat``, ``auth_time`` and ``sub`` after the SDK has accepted a token. This adds to
the SDK's production checks; it never replaces them.

Freshness. Creating a session requires a sign-in at most five minutes old (section
5.1 step 5: ``recent_login_required``). An existing session is never refused because
its sign-in is old.

Raw Firebase ID tokens are accepted as bearer tokens only in ``test`` (section 5.2),
and only against the emulator: ``SessionVerifier`` refuses to be built that way for
an adapter that does not use the emulator.
"""

import logging
import os
import re
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol, TypeIs

import firebase_admin
from firebase_admin import auth as firebase_auth
from firebase_admin import exceptions as firebase_exceptions
from google.auth import exceptions as google_auth_exceptions

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock, SystemClock
from findback_backend.settings import (
    AUTH_EMULATOR_VAR,
    SESSION_TTL_MAX_SECONDS,
    SESSION_TTL_MIN_SECONDS,
    Environment,
    Settings,
)
from findback_contracts.account import DELETED_ACCOUNT_UID

logger = logging.getLogger("findback.auth")

# Every Auth HTTP call is bounded (P6-13); firebase-admin's own default is 120 s.
AUTH_HTTP_TIMEOUT_SECONDS = 10
MAX_UID_LENGTH = 128  # Firebase's limit for uids and the "sub" claim
SIGN_IN_MAX_AGE_SECONDS = 5 * 60  # section 5.1 step 5
# A JWT: three base64url segments (the signature may be empty in the emulator).
_JWT_SHAPE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")

# The token itself is not acceptable: the caller is simply not signed in (401).
_REJECTED: tuple[type[Exception], ...] = (
    firebase_auth.InvalidSessionCookieError,  # includes expired and revoked cookies
    firebase_auth.InvalidIdTokenError,  # includes expired and revoked ID tokens
    firebase_auth.UserDisabledError,
    firebase_auth.UserNotFoundError,
    ValueError,  # firebase-admin's answer to an empty or non-string token
)
# ``create_session_cookie`` reports a bad, revoked or disabled ID token as a plain
# INVALID_ARGUMENT from the server (seen on the emulator: TOKEN_EXPIRED, USER_DISABLED).
_REJECTED_AT_CREATION = (*_REJECTED, firebase_exceptions.InvalidArgumentError)
# Firebase Auth could not give an answer (503). Checked after the rejections, because
# the rejection errors are ``FirebaseError`` subclasses too.
_UNAVAILABLE: tuple[type[Exception], ...] = (
    firebase_exceptions.FirebaseError,  # CertificateFetchError, Unavailable, DeadlineExceeded
    google_auth_exceptions.GoogleAuthError,  # credentials, transport, token refresh
)


class AuthUnavailableError(Exception):
    """Firebase Auth could not verify a token right now. Maps to 503, never 401."""


class SessionRejectedError(Exception):
    """Firebase Auth refused the token. Maps to 401 (or a failed sign-in)."""


class TooManyAttemptsError(SessionRejectedError):
    """Firebase refuses more attempts for this account for a while."""


class RecentLoginRequiredError(SessionRejectedError):
    """The sign-in is too old to start a session (section 5.1: ``recent_login_required``)."""


def is_jwt_shaped(token: str) -> bool:
    return token.isascii() and _JWT_SHAPE.fullmatch(token) is not None


class FirebaseAuth(Protocol):
    """The port: verified claims or a cookie, ``SessionRejectedError`` or
    ``AuthUnavailableError``. Every verification checks revocation."""

    @property
    def uses_emulator(self) -> bool: ...

    def verify_session_cookie(self, cookie: str) -> Mapping[str, Any]: ...

    def verify_id_token(self, token: str) -> Mapping[str, Any]: ...

    def create_session_cookie(self, id_token: str, expires_in_seconds: int) -> str: ...

    def revoke_refresh_tokens(self, uid: str) -> None:
        """Make every session of ``uid`` fail ``check_revoked`` (section 5.4, A1)."""
        ...

    def delete_user(self, uid: str) -> None:
        """Delete the Firebase Auth user (account deletion, amendment AD1).

        A user who no longer exists is not an error: deletion can be retried.
        """
        ...


class FirebaseAdminAuth:
    """``FirebaseAuth`` over firebase-admin, with ``check_revoked=True`` on every check.

    The firebase-admin app is created on first use and has a unique name, so several
    FastAPI apps (tests) never share or clash over global state. ``uses_emulator`` must
    match the process: if ``FIREBASE_AUTH_EMULATOR_HOST`` appears or disappears later,
    every call is refused as unavailable rather than run in the wrong mode.
    """

    def __init__(self, project_id: str, *, uses_emulator: bool) -> None:
        self._project_id = project_id
        self._uses_emulator = uses_emulator
        self._name = f"findback-auth-{uuid.uuid4().hex}"
        self._app: firebase_admin.App | None = None
        self._lock = threading.Lock()

    @property
    def uses_emulator(self) -> bool:
        return self._uses_emulator

    def verify_session_cookie(self, cookie: str) -> Mapping[str, Any]:
        app = self._checked_app()
        return _claims_of(
            self._call(
                lambda: firebase_auth.verify_session_cookie(  # type: ignore[no-untyped-call]
                    cookie, check_revoked=True, app=app
                )
            )
        )

    def verify_id_token(self, token: str) -> Mapping[str, Any]:
        app = self._checked_app()
        return _claims_of(
            self._call(
                lambda: firebase_auth.verify_id_token(  # type: ignore[no-untyped-call]
                    token, check_revoked=True, app=app
                )
            )
        )

    def create_session_cookie(self, id_token: str, expires_in_seconds: int) -> str:
        if not SESSION_TTL_MIN_SECONDS <= expires_in_seconds <= SESSION_TTL_MAX_SECONDS:
            raise ValueError("session lifetime is outside Firebase's limits")
        app = self._checked_app()
        cookie = self._call(
            lambda: firebase_auth.create_session_cookie(  # type: ignore[no-untyped-call]
                id_token, expires_in=timedelta(seconds=expires_in_seconds), app=app
            ),
            rejected=_REJECTED_AT_CREATION,
        )
        if not isinstance(cookie, str) or not is_jwt_shaped(cookie):
            raise AuthUnavailableError("unexpected answer from firebase-admin")
        return cookie

    def revoke_refresh_tokens(self, uid: str) -> None:
        app = self._checked_app()
        try:
            self._call(
                lambda: firebase_auth.revoke_refresh_tokens(  # type: ignore[no-untyped-call]
                    uid, app=app
                ),
                rejected=(firebase_auth.UserNotFoundError,),
            )
        except SessionRejectedError:
            # D8-4: the user was deleted after the session check; no session is left.
            logger.info("revocation: the user no longer exists")

    def delete_user(self, uid: str) -> None:
        app = self._checked_app()
        try:
            self._call(
                lambda: firebase_auth.delete_user(uid, app=app),  # type: ignore[no-untyped-call]
                rejected=(firebase_auth.UserNotFoundError,),
            )
        except SessionRejectedError:
            logger.info("account deletion: the user no longer exists")

    def close(self) -> None:
        with self._lock:
            app, self._app = self._app, None
        if app is not None:
            firebase_admin.delete_app(app)  # type: ignore[no-untyped-call]

    def _checked_app(self) -> firebase_admin.App:
        if bool(os.environ.get(AUTH_EMULATOR_VAR)) is not self._uses_emulator:
            logger.error("auth emulator setting changed after startup; refusing")
            raise AuthUnavailableError("auth emulator setting changed after startup")
        with self._lock:
            if self._app is None:
                options = {
                    "projectId": self._project_id,
                    "httpTimeout": AUTH_HTTP_TIMEOUT_SECONDS,
                }
                self._app = firebase_admin.initialize_app(  # type: ignore[no-untyped-call]
                    options=options, name=self._name
                )
            return self._app

    @staticmethod
    def _call(
        operation: Callable[[], object], rejected: tuple[type[Exception], ...] = _REJECTED
    ) -> object:
        try:
            return operation()
        except rejected as exc:
            raise SessionRejectedError(type(exc).__name__) from None
        except _UNAVAILABLE as exc:
            logger.warning("firebase auth unavailable: %s", type(exc).__name__)
            raise AuthUnavailableError(type(exc).__name__) from None


def _claims_of(answer: object) -> Mapping[str, Any]:
    if not isinstance(answer, Mapping):
        raise AuthUnavailableError("unexpected answer from firebase-admin")
    return answer


def _is_int(value: object) -> TypeIs[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def claims_problem(claims: Mapping[str, Any], now_ms: int) -> str | None:
    """Why verified claims are still unacceptable, or ``None``. Never checks freshness."""
    uid, subject = claims.get("uid"), claims.get("sub")
    if not isinstance(subject, str) or not 0 < len(subject) <= MAX_UID_LENGTH:
        return "sub"
    if uid != subject:
        return "uid"
    if uid == DELETED_ACCOUNT_UID:
        return "reserved uid"
    exp, iat, auth_time = claims.get("exp"), claims.get("iat"), claims.get("auth_time")
    if not (_is_int(exp) and _is_int(iat) and _is_int(auth_time)):
        return "time claims"
    if not 0 < auth_time <= iat < exp or exp - iat > SESSION_TTL_MAX_SECONDS:
        return "time order"
    if now_ms >= exp * 1000:
        return "expired"
    return None


def _actor_of(claims: Mapping[str, Any]) -> Actor:
    name = claims.get("name")
    return Actor.create(claims["uid"], name if isinstance(name, str) else None)


class SessionVerifier:
    """The app's ``ActorVerifier``: a bearer token -> ``Actor``, or ``None`` (401).

    Raises ``AuthUnavailableError`` when Firebase Auth cannot answer (503).
    """

    def __init__(
        self, auth: FirebaseAuth, *, accept_id_tokens: bool = False, clock: Clock | None = None
    ) -> None:
        if accept_id_tokens and not auth.uses_emulator:
            raise ValueError("raw ID tokens are accepted only against the Auth emulator")
        self._auth = auth
        self._accept_id_tokens = accept_id_tokens
        self._clock: Clock = clock if clock is not None else SystemClock()

    @property
    def accepts_id_tokens(self) -> bool:
        return self._accept_id_tokens

    def verify(self, token: str) -> Actor | None:
        # Junk never reaches firebase-admin (which may load credentials on first use).
        if not is_jwt_shaped(token):
            return None
        try:
            claims = self._auth.verify_session_cookie(token)
        except SessionRejectedError as cookie_refusal:
            if not self._accept_id_tokens:
                logger.info("session refused: %s", cookie_refusal)
                return None
            try:
                claims = self._auth.verify_id_token(token)
            except SessionRejectedError as token_refusal:
                logger.info("session and ID token refused: %s", token_refusal)
                return None
        problem = claims_problem(claims, self._clock.now_ms())
        if problem is not None:
            logger.info("session refused by claim check: %s", problem)
            return None
        return _actor_of(claims)


class GoogleSignIn(Protocol):
    """Exchanges a Google ID token for a Firebase ID token (``signInWithIdp``)."""

    def sign_in_with_google(self, google_id_token: str) -> str: ...


@dataclass(frozen=True)
class IssuedSession:
    actor: Actor
    cookie: str  # the Firebase session cookie, for ``auth.cookies.set_session_cookie``


class SessionIssuer:
    """Sign-in steps 4 to 6 (section 5.1), shared by the dev login and Google OAuth,
    and logout revocation (section 5.4).

    Google ID token -> ``signInWithIdp`` -> ``verify_id_token(check_revoked=True)`` and
    the claim checks -> sign-in at most five minutes old -> ``create_session_cookie``.
    Raises ``SessionRejectedError`` (``RecentLoginRequiredError`` for a stale sign-in)
    or ``AuthUnavailableError``.
    """

    def __init__(
        self,
        auth: FirebaseAuth,
        identity: GoogleSignIn,
        *,
        ttl_seconds: int,
        clock: Clock | None = None,
    ) -> None:
        self._auth = auth
        self._identity = identity
        self._ttl_seconds = ttl_seconds
        self._clock: Clock = clock if clock is not None else SystemClock()

    def sign_in_with_google(self, google_id_token: str) -> IssuedSession:
        return self.start(self._identity.sign_in_with_google(google_id_token))

    def start(self, firebase_id_token: str) -> IssuedSession:
        """Steps 5 and 6 for a Firebase ID token that Firebase has just issued to us."""
        claims = self._auth.verify_id_token(firebase_id_token)
        now_ms = self._clock.now_ms()
        problem = claims_problem(claims, now_ms)
        if problem is not None:
            raise SessionRejectedError(f"claim check: {problem}")
        if now_ms - claims["auth_time"] * 1000 > SIGN_IN_MAX_AGE_SECONDS * 1000:
            raise RecentLoginRequiredError("sign-in older than five minutes")
        cookie = self._auth.create_session_cookie(firebase_id_token, self._ttl_seconds)
        return IssuedSession(actor=_actor_of(claims), cookie=cookie)

    def revoke_sessions(self, uid: str) -> None:
        """Logout (section 5.4): every session of ``uid``, on every device, ends now.

        Raises ``AuthUnavailableError`` if Firebase cannot answer. A session created in
        the same second survives, because ``validSince`` has one-second resolution.
        """
        self._auth.revoke_refresh_tokens(uid)

    def delete_user(self, uid: str) -> None:
        """Account deletion's last step: the sign-in record itself (amendment AD1)."""
        self._auth.delete_user(uid)


def firebase_admin_auth_for(settings: Settings) -> FirebaseAdminAuth:
    return FirebaseAdminAuth(settings.firebase_project_id, uses_emulator=settings.uses_emulators)


def session_verifier_for(settings: Settings, auth: FirebaseAuth) -> SessionVerifier:
    """The default verifier: raw ID tokens are accepted in ``test`` only (section 5.2)."""
    accept_id_tokens = settings.env is Environment.TEST and settings.uses_emulators
    return SessionVerifier(auth, accept_id_tokens=accept_id_tokens)
