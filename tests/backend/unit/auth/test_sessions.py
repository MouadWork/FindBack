"""Session verification and creation (auth/sessions.py, Phase 6 steps 5-6), offline."""

from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

import firebase_admin
import pytest
from firebase_admin import auth as firebase_auth
from firebase_admin import exceptions as firebase_exceptions
from google.auth import exceptions as google_auth_exceptions

from findback_backend.auth.sessions import (
    AUTH_HTTP_TIMEOUT_SECONDS,
    SIGN_IN_MAX_AGE_SECONDS,
    AuthUnavailableError,
    FirebaseAdminAuth,
    RecentLoginRequiredError,
    SessionIssuer,
    SessionRejectedError,
    SessionVerifier,
    firebase_admin_auth_for,
    session_verifier_for,
)
from findback_backend.domain.actor import DEFAULT_DISPLAY_NAME, Actor
from findback_backend.settings import (
    AUTH_EMULATOR_VAR,
    SESSION_TTL_MAX_SECONDS,
    SESSION_TTL_MIN_SECONDS,
    Environment,
)
from tests._factories import settings_for
from tests.fakes.clock import FakeClock

START_MS = 1_800_000_000_000
NOW = START_MS // 1000
TOKEN = "aaaa.bbbb.cccc"  # noqa: S105 (a JWT-shaped test value, not a secret)
Outcome = Mapping[str, Any] | Exception


def claims(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "uid": "u1",
        "sub": "u1",
        "name": "Amine",
        "auth_time": NOW - 60,
        "iat": NOW - 60,
        "exp": NOW + 3600,
    }
    base.update(changes)
    return {key: value for key, value in base.items() if value is not ...}


class FakeAuth:
    def __init__(
        self,
        cookie: Outcome,
        id_token: Outcome | None = None,
        *,
        created: str | Exception = "new.session.cookie",
        uses_emulator: bool = True,
    ) -> None:
        self._outcomes = {
            "cookie": cookie,
            "id_token": id_token if id_token is not None else SessionRejectedError("x"),
        }
        self._created = created
        self._uses_emulator = uses_emulator
        self.calls: list[tuple[str, str]] = []
        self.created: list[tuple[str, int]] = []

    @property
    def uses_emulator(self) -> bool:
        return self._uses_emulator

    def create_session_cookie(self, id_token: str, expires_in_seconds: int) -> str:
        self.created.append((id_token, expires_in_seconds))
        if isinstance(self._created, Exception):
            raise self._created
        return self._created

    def _answer(self, kind: str, token: str) -> Mapping[str, Any]:
        self.calls.append((kind, token))
        outcome = self._outcomes[kind]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def verify_session_cookie(self, cookie: str) -> Mapping[str, Any]:
        return self._answer("cookie", cookie)

    def verify_id_token(self, token: str) -> Mapping[str, Any]:
        return self._answer("id_token", token)

    def revoke_refresh_tokens(self, uid: str) -> None:
        self.calls.append(("revoke", uid))

    def delete_user(self, uid: str) -> None:
        self.calls.append(("delete", uid))


def verifier(auth: FakeAuth, *, ids: bool = False, now_ms: int = START_MS) -> SessionVerifier:
    return SessionVerifier(auth, accept_id_tokens=ids, clock=FakeClock(now_ms))


# --- accepted sessions ----------------------------------------------------------------


def test_valid_session_gives_the_actor() -> None:
    auth = FakeAuth(claims())
    assert verifier(auth).verify(TOKEN) == Actor.create("u1", "Amine")
    assert auth.calls == [("cookie", TOKEN)]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("amine@example.edu", "amine"),
        (None, DEFAULT_DISPLAY_NAME),
        (..., DEFAULT_DISPLAY_NAME),
        (42, DEFAULT_DISPLAY_NAME),
        ("  ", DEFAULT_DISPLAY_NAME),
    ],
)
def test_display_name_never_contains_an_email(name: object, expected: str) -> None:
    actor = verifier(FakeAuth(claims(name=name))).verify(TOKEN)
    assert actor == Actor(uid="u1", display_name=expected)


def test_old_sign_in_does_not_end_an_existing_session() -> None:
    # Freshness (5 min) applies when a session is created, never to existing sessions.
    old = claims(auth_time=NOW - 4 * 24 * 3600, iat=NOW - 4 * 24 * 3600, exp=NOW + 3600)
    assert verifier(FakeAuth(old)).verify(TOKEN) == Actor.create("u1", "Amine")


def test_longest_session_lifetime_is_accepted() -> None:
    longest = claims(iat=NOW - 60, auth_time=NOW - 60, exp=NOW - 60 + SESSION_TTL_MAX_SECONDS)
    assert verifier(FakeAuth(longest)).verify(TOKEN) is not None


def test_emulator_style_token_with_empty_signature_reaches_firebase() -> None:
    auth = FakeAuth(claims())
    assert verifier(auth).verify("aaaa.bbbb.") is not None
    assert auth.calls == [("cookie", "aaaa.bbbb.")]


# --- refused before Firebase is asked -------------------------------------------------


@pytest.mark.parametrize(
    "token",
    [
        "anything",
        "a.b",
        "a.b.c.d",
        ".b.c",
        "a..c",
        "a b.c.d",
        "aa+a.bbbb.cccc",
        "aaaa.bb/b.cccc",
        "aaaa.bbbb.cc=",
        "\u00e4aaa.bbbb.cccc",
        "",
    ],
)
def test_junk_tokens_never_reach_firebase(token: str) -> None:
    auth = FakeAuth(claims())
    assert verifier(auth, ids=True).verify(token) is None
    assert auth.calls == []


# --- refusals from Firebase -----------------------------------------------------------


def test_rejected_cookie_is_refused_without_trying_an_id_token() -> None:
    auth = FakeAuth(SessionRejectedError("RevokedSessionCookieError"), id_token=claims())
    assert verifier(auth).verify(TOKEN) is None
    assert auth.calls == [("cookie", TOKEN)]


def test_id_token_is_tried_only_when_accepted() -> None:
    auth = FakeAuth(SessionRejectedError("InvalidSessionCookieError"), id_token=claims())
    assert verifier(auth, ids=True).verify(TOKEN) == Actor.create("u1", "Amine")
    assert auth.calls == [("cookie", TOKEN), ("id_token", TOKEN)]


def test_rejected_cookie_and_id_token_are_refused() -> None:
    auth = FakeAuth(SessionRejectedError("a"), id_token=SessionRejectedError("b"))
    assert verifier(auth, ids=True).verify(TOKEN) is None
    assert [kind for kind, _ in auth.calls] == ["cookie", "id_token"]


def test_valid_cookie_never_falls_back_to_an_id_token() -> None:
    auth = FakeAuth(claims(), id_token=claims(uid="other", sub="other"))
    assert verifier(auth, ids=True).verify(TOKEN) == Actor.create("u1", "Amine")
    assert auth.calls == [("cookie", TOKEN)]


def test_claim_checks_apply_to_id_tokens_too() -> None:
    auth = FakeAuth(SessionRejectedError("x"), id_token=claims(exp=NOW))
    assert verifier(auth, ids=True).verify(TOKEN) is None


def test_outage_on_the_cookie_is_not_a_refusal() -> None:
    auth = FakeAuth(AuthUnavailableError("UnavailableError"), id_token=claims())
    with pytest.raises(AuthUnavailableError):
        verifier(auth, ids=True).verify(TOKEN)
    assert auth.calls == [("cookie", TOKEN)]


def test_outage_on_the_id_token_is_not_a_refusal() -> None:
    auth = FakeAuth(SessionRejectedError("x"), id_token=AuthUnavailableError("y"))
    with pytest.raises(AuthUnavailableError):
        verifier(auth, ids=True).verify(TOKEN)


# --- independent claim checks (the emulator checks neither signature nor expiry) ------


def test_expiry_is_checked_independently_to_the_millisecond() -> None:
    session = claims(exp=NOW + 1)
    assert verifier(FakeAuth(session), now_ms=START_MS + 999).verify(TOKEN) is not None
    assert verifier(FakeAuth(session), now_ms=START_MS + 1000).verify(TOKEN) is None


def test_expired_session_accepted_by_firebase_is_still_refused() -> None:
    expired = claims(iat=NOW - 7200, auth_time=NOW - 7200, exp=NOW - 10)
    assert verifier(FakeAuth(expired)).verify(TOKEN) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": ...},
        {"iat": ...},
        {"auth_time": ...},
        {"exp": str(NOW + 3600)},
        {"iat": float(NOW - 60)},
        {"auth_time": True},
        {"exp": None},
        {"auth_time": 0},
        {"auth_time": -5, "iat": -5},
        {"auth_time": NOW - 30, "iat": NOW - 60},  # sign-in after issue
        {"iat": NOW + 3600},  # issued at expiry
        {"iat": NOW + 4000, "auth_time": NOW + 4000},  # issued after expiry
        {"iat": NOW - SESSION_TTL_MAX_SECONDS, "auth_time": NOW - SESSION_TTL_MAX_SECONDS},
        {"sub": ...},
        {"sub": ""},
        {"sub": 7},
        {"sub": "u" * 129, "uid": "u" * 129},
        {"uid": "u2"},
        {"uid": ...},
        {"uid": "deleted-account", "sub": "deleted-account"},  # reserved (AD1)
    ],
)
def test_invalid_claims_are_refused(changes: dict[str, Any]) -> None:
    assert verifier(FakeAuth(claims(**changes))).verify(TOKEN) is None


def test_longest_uid_is_accepted() -> None:
    uid = "u" * 128
    assert verifier(FakeAuth(claims(uid=uid, sub=uid))).verify(TOKEN) == Actor.create(uid, "Amine")


# --- the firebase-admin adapter -------------------------------------------------------


def make_error(cls: type[Exception], *args: object) -> Exception:
    return cls(*args)


REJECTED = [
    make_error(firebase_auth.InvalidSessionCookieError, "bad"),
    make_error(firebase_auth.ExpiredSessionCookieError, "expired", None),
    make_error(firebase_auth.RevokedSessionCookieError, "revoked"),
    make_error(firebase_auth.InvalidIdTokenError, "bad"),
    make_error(firebase_auth.ExpiredIdTokenError, "expired", None),
    make_error(firebase_auth.RevokedIdTokenError, "revoked"),
    make_error(firebase_auth.UserDisabledError, "disabled"),
    make_error(firebase_auth.UserNotFoundError, "deleted"),
    ValueError("Illegal session cookie provided"),
]
UNAVAILABLE = [
    make_error(firebase_auth.CertificateFetchError, "certs", None),
    make_error(firebase_exceptions.UnavailableError, "down"),
    make_error(firebase_exceptions.DeadlineExceededError, "slow"),
    make_error(firebase_exceptions.InternalError, "500"),
    make_error(firebase_exceptions.UnknownError, "?"),
    make_error(firebase_exceptions.PermissionDeniedError, "iam"),
    make_error(firebase_exceptions.ResourceExhaustedError, "quota"),
    make_error(firebase_exceptions.InvalidArgumentError, "server said invalid"),
    make_error(google_auth_exceptions.DefaultCredentialsError, "no credentials"),
    make_error(google_auth_exceptions.TransportError, "dns"),
    make_error(google_auth_exceptions.RefreshError, "refresh"),
]


def raiser(error: Exception) -> Callable[[], object]:
    def call() -> object:
        raise error

    return call


@pytest.mark.parametrize("error", REJECTED, ids=lambda e: type(e).__name__)
def test_token_refusals_become_session_rejected(error: Exception) -> None:
    with pytest.raises(SessionRejectedError) as info:
        FirebaseAdminAuth._call(raiser(error))
    assert info.value.__cause__ is None
    assert str(info.value) == type(error).__name__


@pytest.mark.parametrize("error", UNAVAILABLE, ids=lambda e: type(e).__name__)
def test_infrastructure_failures_become_unavailable(error: Exception) -> None:
    with pytest.raises(AuthUnavailableError) as info:
        FirebaseAdminAuth._call(raiser(error))
    assert str(info.value) == type(error).__name__


@pytest.mark.parametrize("error", [RuntimeError("bug"), KeyError("uid"), TypeError("x")])
def test_unexpected_errors_are_not_reclassified(error: Exception) -> None:
    with pytest.raises(type(error)):
        FirebaseAdminAuth._call(raiser(error))


def test_mapping_answer_is_returned() -> None:
    assert FirebaseAdminAuth._call(lambda: {"uid": "u1"}) == {"uid": "u1"}


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def cookie(self, token: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append((token, kwargs))
        return claims()

    def id_token(self, token: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append((token, kwargs))
        return claims()


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    rec = Recorder()
    monkeypatch.setattr(firebase_auth, "verify_session_cookie", rec.cookie)
    monkeypatch.setattr(firebase_auth, "verify_id_token", rec.id_token)
    return rec


def test_adapter_checks_revocation_on_every_cookie(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    adapter = FirebaseAdminAuth("findback-campus-prod", uses_emulator=False)
    try:
        assert adapter.verify_session_cookie(TOKEN) == claims()
        adapter.verify_session_cookie(TOKEN)
        (_, first), (_, second) = recorder.calls
        assert first["check_revoked"] is True
        app = first["app"]
        assert second["app"] is app  # created once, then reused
        assert app.name.startswith("findback-auth-")
        assert app.options.get("projectId") == "findback-campus-prod"
        assert app.options.get("httpTimeout") == AUTH_HTTP_TIMEOUT_SECONDS
    finally:
        adapter.close()


def test_adapter_checks_revocation_on_emulator_id_tokens(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(AUTH_EMULATOR_VAR, "127.0.0.1:9099")
    adapter = FirebaseAdminAuth("demo-findback-test", uses_emulator=True)
    try:
        assert adapter.verify_id_token(TOKEN) == claims()
        assert recorder.calls[0][1]["check_revoked"] is True
    finally:
        adapter.close()


def test_adapter_verifies_id_tokens_in_production_for_sign_in(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sign-in step 5 needs verify_id_token in prod. Accepting raw ID tokens as *bearer*
    # tokens is a separate matter, locked in SessionVerifier (see the tests below).
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    adapter = FirebaseAdminAuth("findback-campus-prod", uses_emulator=False)
    try:
        assert adapter.verify_id_token(TOKEN) == claims()
        assert recorder.calls[0][1]["check_revoked"] is True
    finally:
        adapter.close()


@pytest.mark.parametrize("method", ["verify_session_cookie", "verify_id_token"])
def test_adapter_refuses_an_answer_that_is_not_claims(
    method: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    monkeypatch.setattr(firebase_auth, method, lambda *_a, **_k: "not claims")
    adapter = FirebaseAdminAuth("findback-campus-prod", uses_emulator=False)
    try:
        with pytest.raises(AuthUnavailableError):
            getattr(adapter, method)(TOKEN)
    finally:
        adapter.close()


class CookieMaker:
    def __init__(self, answer: object) -> None:
        self.answer = answer
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, id_token: str, **kwargs: Any) -> object:
        self.calls.append((id_token, kwargs))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def cookie_adapter(
    monkeypatch: pytest.MonkeyPatch, answer: object
) -> tuple[FirebaseAdminAuth, CookieMaker]:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    maker = CookieMaker(answer)
    monkeypatch.setattr(firebase_auth, "create_session_cookie", maker)
    return FirebaseAdminAuth("findback-campus-prod", uses_emulator=False), maker


def test_adapter_creates_a_session_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, maker = cookie_adapter(monkeypatch, "made.session.cookie")
    try:
        assert adapter.create_session_cookie(TOKEN, 3600) == "made.session.cookie"
        ((id_token, kwargs),) = maker.calls
        assert id_token == TOKEN
        assert kwargs["expires_in"] == timedelta(seconds=3600)
        assert kwargs["app"].name.startswith("findback-auth-")
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "seconds",
    [SESSION_TTL_MIN_SECONDS - 1, SESSION_TTL_MAX_SECONDS + 1, 0, -1],
)
def test_adapter_refuses_session_lifetimes_firebase_would_refuse(
    seconds: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, maker = cookie_adapter(monkeypatch, "made.session.cookie")
    with pytest.raises(ValueError, match="outside Firebase's limits"):
        adapter.create_session_cookie(TOKEN, seconds)
    assert maker.calls == []
    adapter.close()


@pytest.mark.parametrize("seconds", [SESSION_TTL_MIN_SECONDS, SESSION_TTL_MAX_SECONDS])
def test_adapter_accepts_firebase_lifetime_limits(
    seconds: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, maker = cookie_adapter(monkeypatch, "made.session.cookie")
    try:
        adapter.create_session_cookie(TOKEN, seconds)
        assert maker.calls[0][1]["expires_in"] == timedelta(seconds=seconds)
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "error",
    [
        # Firebase answers a revoked/disabled/expired ID token with INVALID_ARGUMENT here.
        make_error(firebase_exceptions.InvalidArgumentError, "TOKEN_EXPIRED"),
        make_error(firebase_auth.UserDisabledError, "disabled"),
        make_error(firebase_auth.InvalidIdTokenError, "bad"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_refused_id_token_creates_no_session(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _ = cookie_adapter(monkeypatch, error)
    try:
        with pytest.raises(SessionRejectedError):
            adapter.create_session_cookie(TOKEN, 3600)
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "error",
    [
        make_error(firebase_exceptions.UnavailableError, "down"),
        make_error(google_auth_exceptions.DefaultCredentialsError, "no credentials"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_outage_while_creating_a_session_is_unavailable(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _ = cookie_adapter(monkeypatch, error)
    try:
        with pytest.raises(AuthUnavailableError):
            adapter.create_session_cookie(TOKEN, 3600)
    finally:
        adapter.close()


@pytest.mark.parametrize("answer", [None, b"a.b.c", "not-a-cookie", "a.b.c d"])
def test_unexpected_session_cookie_is_unavailable(
    answer: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _ = cookie_adapter(monkeypatch, answer)
    try:
        with pytest.raises(AuthUnavailableError):
            adapter.create_session_cookie(TOKEN, 3600)
    finally:
        adapter.close()


@pytest.mark.parametrize("uses_emulator", [True, False])
def test_adapter_refuses_when_the_emulator_setting_changed(
    uses_emulator: bool, recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    if uses_emulator:
        monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    else:
        monkeypatch.setenv(AUTH_EMULATOR_VAR, "127.0.0.1:9099")
    adapter = FirebaseAdminAuth("demo-findback-test", uses_emulator=uses_emulator)
    with pytest.raises(AuthUnavailableError):
        adapter.verify_session_cookie(TOKEN)
    assert recorder.calls == []
    adapter.close()


def test_adapter_creates_nothing_until_used_and_closes_once(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    del recorder
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    before = set(firebase_admin._apps)
    adapter = FirebaseAdminAuth("findback-campus-prod", uses_emulator=False)
    assert set(firebase_admin._apps) == before
    adapter.verify_session_cookie(TOKEN)
    assert len(set(firebase_admin._apps) - before) == 1
    adapter.close()
    adapter.close()  # closing twice is harmless
    assert set(firebase_admin._apps) == before


def test_two_adapters_never_share_an_app(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    first = FirebaseAdminAuth("findback-campus-prod", uses_emulator=False)
    second = FirebaseAdminAuth("findback-campus-prod", uses_emulator=False)
    try:
        first.verify_session_cookie(TOKEN)
        second.verify_session_cookie(TOKEN)
        assert recorder.calls[0][1]["app"] is not recorder.calls[1][1]["app"]
    finally:
        first.close()
        second.close()


# --- the default verifier per environment ---------------------------------------------


@pytest.mark.parametrize(
    ("env", "accepts_id_tokens"),
    [(Environment.DEV, False), (Environment.TEST, True), (Environment.PROD, False)],
)
def test_raw_id_tokens_are_accepted_in_test_only(
    env: Environment, accepts_id_tokens: bool, request: pytest.FixtureRequest
) -> None:
    if env is not Environment.PROD:
        request.getfixturevalue("emulator_env")
    settings = settings_for(env)
    adapter = firebase_admin_auth_for(settings)
    session_verifier = session_verifier_for(settings, adapter)
    assert session_verifier.accepts_id_tokens is accepts_id_tokens
    assert adapter.uses_emulator is (env is not Environment.PROD)
    assert adapter._project_id == settings.firebase_project_id


def test_raw_id_tokens_are_never_accepted_without_the_emulator() -> None:
    with pytest.raises(ValueError, match="only against the Auth emulator"):
        SessionVerifier(FakeAuth(claims(), uses_emulator=False), accept_id_tokens=True)


def test_without_the_emulator_only_session_cookies_are_accepted() -> None:
    auth = FakeAuth(SessionRejectedError("x"), claims(), uses_emulator=False)
    assert SessionVerifier(auth).verify(TOKEN) is None
    assert auth.calls == [("cookie", TOKEN)]


# --- the session issuer (sign-in steps 4 to 6) ----------------------------------------

GOOGLE_TOKEN = "google.id.token"  # noqa: S105 (a JWT-shaped test value, not a secret)
FIREBASE_TOKEN = "firebase.id.token"  # noqa: S105 (a JWT-shaped test value, not a secret)


class FakeIdentity:
    def __init__(self, outcome: str | Exception = FIREBASE_TOKEN) -> None:
        self.outcome = outcome
        self.calls: list[str] = []

    def sign_in_with_google(self, google_id_token: str) -> str:
        self.calls.append(google_id_token)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def issuer(
    auth: FakeAuth, identity: FakeIdentity | None = None, *, now_ms: int = START_MS
) -> SessionIssuer:
    return SessionIssuer(
        auth, identity or FakeIdentity(), ttl_seconds=432_000, clock=FakeClock(now_ms)
    )


def test_sign_in_runs_steps_4_to_6_in_order() -> None:
    auth = FakeAuth(SessionRejectedError("unused"), claims())
    identity = FakeIdentity()
    issued = issuer(auth, identity).sign_in_with_google(GOOGLE_TOKEN)
    assert identity.calls == [GOOGLE_TOKEN]
    assert auth.calls == [("id_token", FIREBASE_TOKEN)]
    assert auth.created == [(FIREBASE_TOKEN, 432_000)]
    assert issued.cookie == "new.session.cookie"
    assert issued.actor == Actor.create("u1", "Amine")


def test_sign_in_exactly_five_minutes_old_is_fresh_enough() -> None:
    auth_time = NOW - SIGN_IN_MAX_AGE_SECONDS
    auth = FakeAuth(SessionRejectedError("x"), claims(auth_time=auth_time, iat=auth_time))
    assert issuer(auth).sign_in_with_google(GOOGLE_TOKEN).cookie == "new.session.cookie"


def test_stale_sign_in_requires_a_recent_login_and_creates_nothing() -> None:
    auth_time = NOW - SIGN_IN_MAX_AGE_SECONDS
    auth = FakeAuth(SessionRejectedError("x"), claims(auth_time=auth_time, iat=auth_time))
    with pytest.raises(RecentLoginRequiredError):
        issuer(auth, now_ms=START_MS + 1).sign_in_with_google(GOOGLE_TOKEN)
    assert auth.created == []


def test_recent_login_required_is_a_rejection() -> None:
    assert issubclass(RecentLoginRequiredError, SessionRejectedError)


@pytest.mark.parametrize(
    "changes",
    [{"uid": "other"}, {"exp": NOW}, {"auth_time": NOW, "iat": NOW - 60}, {"sub": ""}],
)
def test_bad_claims_create_no_session(changes: dict[str, Any]) -> None:
    auth = FakeAuth(SessionRejectedError("x"), claims(**changes))
    with pytest.raises(SessionRejectedError, match="claim check"):
        issuer(auth).sign_in_with_google(GOOGLE_TOKEN)
    assert auth.created == []


@pytest.mark.parametrize("error", [SessionRejectedError("no"), AuthUnavailableError("down")])
def test_identity_failures_pass_through(error: Exception) -> None:
    auth = FakeAuth(SessionRejectedError("x"), claims())
    with pytest.raises(type(error)):
        issuer(auth, FakeIdentity(error)).sign_in_with_google(GOOGLE_TOKEN)
    assert auth.calls == []
    assert auth.created == []


@pytest.mark.parametrize("error", [SessionRejectedError("no"), AuthUnavailableError("down")])
def test_verification_failures_pass_through(error: Exception) -> None:
    auth = FakeAuth(SessionRejectedError("x"), error)
    with pytest.raises(type(error)):
        issuer(auth).sign_in_with_google(GOOGLE_TOKEN)
    assert auth.created == []


@pytest.mark.parametrize("error", [SessionRejectedError("no"), AuthUnavailableError("down")])
def test_cookie_creation_failures_pass_through(error: Exception) -> None:
    auth = FakeAuth(SessionRejectedError("x"), claims(), created=error)
    with pytest.raises(type(error)):
        issuer(auth).sign_in_with_google(GOOGLE_TOKEN)


# --- logout revocation (section 5.4) ------------------------------------------------


def test_issuer_revokes_every_session_of_the_user() -> None:
    auth = FakeAuth(SessionRejectedError("x"))
    issuer(auth).revoke_sessions("u1")
    assert auth.calls == [("revoke", "u1")]


class Revoker:
    def __init__(self, answer: object) -> None:
        self.answer = answer
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, uid: str, **kwargs: Any) -> object:
        self.calls.append((uid, kwargs))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def revoke_adapter(
    monkeypatch: pytest.MonkeyPatch, answer: object
) -> tuple[FirebaseAdminAuth, Revoker]:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    revoker = Revoker(answer)
    monkeypatch.setattr(firebase_auth, "revoke_refresh_tokens", revoker)
    return FirebaseAdminAuth("findback-campus-prod", uses_emulator=False), revoker


def test_adapter_revokes_through_its_own_app(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, revoker = revoke_adapter(monkeypatch, None)
    try:
        adapter.revoke_refresh_tokens("u1")
        ((uid, kwargs),) = revoker.calls
        assert uid == "u1"
        assert kwargs["app"].name.startswith("findback-auth-")
    finally:
        adapter.close()


def test_revoking_a_deleted_user_is_done(monkeypatch: pytest.MonkeyPatch) -> None:
    # D8-4: the user disappeared after the session check; nothing is left to revoke.
    adapter, revoker = revoke_adapter(
        monkeypatch, make_error(firebase_auth.UserNotFoundError, "deleted")
    )
    try:
        adapter.revoke_refresh_tokens("u1")
        assert len(revoker.calls) == 1
    finally:
        adapter.close()


@pytest.mark.parametrize("error", UNAVAILABLE, ids=lambda e: type(e).__name__)
def test_outage_while_revoking_is_unavailable(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _ = revoke_adapter(monkeypatch, error)
    try:
        with pytest.raises(AuthUnavailableError):
            adapter.revoke_refresh_tokens("u1")
    finally:
        adapter.close()


@pytest.mark.parametrize(
    "error",
    [
        ValueError("Illegal uid"),
        make_error(firebase_auth.UserDisabledError, "disabled"),
        RuntimeError("bug"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_other_revocation_errors_are_not_treated_as_done(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _ = revoke_adapter(monkeypatch, error)
    try:
        with pytest.raises(Exception) as info:  # noqa: PT011 (each case checked below)
            adapter.revoke_refresh_tokens("u1")
        assert not isinstance(info.value, SessionRejectedError)
    finally:
        adapter.close()


# --- account deletion (amendment AD1) --------------------------------------------------


def test_issuer_deletes_the_sign_in_record() -> None:
    auth = FakeAuth(SessionRejectedError("x"))
    issuer(auth).delete_user("u1")
    assert auth.calls == [("delete", "u1")]


def delete_adapter(
    monkeypatch: pytest.MonkeyPatch, answer: object
) -> tuple[FirebaseAdminAuth, Revoker]:
    monkeypatch.delenv(AUTH_EMULATOR_VAR, raising=False)
    deleter = Revoker(answer)
    monkeypatch.setattr(firebase_auth, "delete_user", deleter)
    return FirebaseAdminAuth("findback-campus-prod", uses_emulator=False), deleter


def test_adapter_deletes_through_its_own_app(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, deleter = delete_adapter(monkeypatch, None)
    try:
        adapter.delete_user("u1")
        ((uid, kwargs),) = deleter.calls
        assert uid == "u1"
        assert kwargs["app"].name.startswith("findback-auth-")
    finally:
        adapter.close()


def test_deleting_a_user_already_gone_is_done(monkeypatch: pytest.MonkeyPatch) -> None:
    # A repeated deletion (after a failure in a later step) must be able to finish.
    adapter, deleter = delete_adapter(
        monkeypatch, make_error(firebase_auth.UserNotFoundError, "deleted")
    )
    try:
        adapter.delete_user("u1")
        assert len(deleter.calls) == 1
    finally:
        adapter.close()


@pytest.mark.parametrize("error", UNAVAILABLE, ids=lambda e: type(e).__name__)
def test_outage_while_deleting_is_unavailable(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, _ = delete_adapter(monkeypatch, error)
    try:
        with pytest.raises(AuthUnavailableError):
            adapter.delete_user("u1")
    finally:
        adapter.close()
