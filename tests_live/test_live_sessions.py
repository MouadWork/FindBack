# ruff: noqa: S101 (assert is how pytest tests are written; see pyproject.toml for tests/)
"""L2 to L5: real Firebase ID tokens and session cookies through the app's own checks.

L2, L3 and L4 share one user and one five-minute cookie; L5 uses one user per case.
Needs ``FINDBACK_LIVE_ALLOW_WRITES=1``. Every user is deleted when the module ends.
"""

import base64
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import pytest
from google.auth import jwt as google_jwt
from tests_live._gate import VERIFICATION_PROJECT
from tests_live._guard import SESSION_SECONDS, Call
from tests_live._live_run import LiveRun, SignedIn, issued_at, wait_past

from findback_backend.auth.sessions import (
    SIGN_IN_MAX_AGE_SECONDS,
    SessionRejectedError,
    SessionVerifier,
    claims_problem,
)
from findback_backend.domain.clock import SystemClock

ID_TOKEN_ISSUER = f"https://securetoken.google.com/{VERIFICATION_PROJECT}"
COOKIE_ISSUER = f"https://session.firebase.google.com/{VERIFICATION_PROJECT}"


@dataclass(frozen=True, repr=False)
class Session:
    cookie: str


def _header(token: str) -> dict[str, Any]:
    return dict(google_jwt.decode_header(token))  # type: ignore[no-untyped-call]


def _unverified(token: str) -> dict[str, Any]:
    return dict(google_jwt.decode(token, verify=False))  # type: ignore[no-untyped-call]


@pytest.fixture(scope="module")
def core(run: LiveRun) -> SignedIn:
    limits = {Call.TOKEN: 1, Call.LOOKUP: 1, Call.SIGN_IN: 1}
    with run.allow(limits, retries=False):
        return run.sign_in("core")


@pytest.fixture(scope="module")
def session(run: LiveRun, core: SignedIn) -> Session:
    with run.allow({Call.TOKEN: 1, Call.CREATE_COOKIE: 1}, retries=False):
        return Session(run.auth.create_session_cookie(core.id_token, SESSION_SECONDS))


# --- L2 -------------------------------------------------------------------------------


def test_l2_real_id_token_passes_our_checks(run: LiveRun, core: SignedIn) -> None:
    assert issued_at(_unverified(core.id_token)) <= time.time()  # else this PC's clock is behind
    limits = {Call.TOKEN: 1, Call.ID_CERTS: 1, Call.LOOKUP: 1}
    with run.allow(limits, retries=False):
        claims = run.auth.verify_id_token(core.id_token)
    now_ms = SystemClock().now_ms()
    assert claims_problem(claims, now_ms) is None
    assert (claims["uid"], claims["aud"]) == (core.uid, VERIFICATION_PROJECT)
    assert claims["iss"] == ID_TOKEN_ISSUER
    assert claims["firebase"]["sign_in_provider"] == "custom"
    assert now_ms - claims["auth_time"] * 1000 <= SIGN_IN_MAX_AGE_SECONDS * 1000
    assert _header(core.id_token)["alg"] == "RS256"


# --- L3 -------------------------------------------------------------------------------


def test_l3_real_session_cookie_passes_our_checks(
    run: LiveRun, core: SignedIn, session: Session
) -> None:
    limits = {Call.TOKEN: 1, Call.COOKIE_CERTS: 1, Call.LOOKUP: 1}
    with run.allow(limits, retries=False):
        claims = run.auth.verify_session_cookie(session.cookie)
    assert claims_problem(claims, SystemClock().now_ms()) is None
    assert (claims["uid"], claims["aud"]) == (core.uid, VERIFICATION_PROJECT)
    assert claims["iss"] == COOKIE_ISSUER
    assert claims["exp"] - claims["iat"] == SESSION_SECONDS
    assert _header(session.cookie)["alg"] == "RS256"


def test_l3_raw_id_token_is_not_a_session(run: LiveRun, core: SignedIn) -> None:
    with run.allow({}, retries=False):  # refused before any request
        assert SessionVerifier(run.auth).verify(core.id_token) is None


# --- L4 -------------------------------------------------------------------------------


def _segment(data: Mapping[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def other_user(cookie: str) -> str:
    header, _, signature = cookie.split(".")
    claims = _unverified(cookie)
    return ".".join((header, _segment(claims | {"sub": f"{claims['sub']}-other"}), signature))


def other_signature(cookie: str) -> str:
    header, payload, signature = cookie.split(".")
    middle = len(signature) // 2  # the last character may carry unused bits
    changed = "A" if signature[middle] != "A" else "B"
    return ".".join((header, payload, signature[:middle] + changed + signature[middle + 1 :]))


def unsigned(cookie: str) -> str:
    _, payload, _ = cookie.split(".")
    return ".".join((_segment(_header(cookie) | {"alg": "none"}), payload, ""))


def unsigned_with_old_signature(cookie: str) -> str:
    return unsigned(cookie) + cookie.split(".")[2]


@pytest.mark.parametrize(
    "tamper", [other_user, other_signature, unsigned, unsigned_with_old_signature]
)
def test_l4_tampered_cookie_is_refused(
    run: LiveRun, session: Session, tamper: Callable[[str], str]
) -> None:
    # One lookup only: it belongs to the untouched cookie, which must be accepted. The
    # certificates are normally cached; each check may read them in case they aren't.
    limits = {Call.TOKEN: 1, Call.COOKIE_CERTS: 2, Call.LOOKUP: 1}
    with run.allow(limits, retries=False) as scope:
        run.auth.verify_session_cookie(session.cookie)
        with pytest.raises(SessionRejectedError):
            run.auth.verify_session_cookie(tamper(session.cookie))
    assert scope.used[Call.LOOKUP] == 1


# --- L5 -------------------------------------------------------------------------------


def _accepted_then_refused(
    run: LiveRun, scenario: str, change: Callable[[str], None], extra: dict[Call, int]
) -> tuple[str, str]:
    """The reasons for refusing the session cookie and the ID token after ``change``."""
    limits = {
        Call.TOKEN: 2,
        Call.LOOKUP: 5,  # before sign-in, then both tokens before and after the change
        Call.SIGN_IN: 1,
        Call.CREATE_COOKIE: 1,
        Call.ID_CERTS: 2,
        Call.COOKIE_CERTS: 2,
    } | extra
    with run.allow(limits, retries=False):
        user = run.sign_in(scenario)
        cookie = run.auth.create_session_cookie(user.id_token, SESSION_SECONDS)
        issued = max(
            issued_at(run.auth.verify_session_cookie(cookie)),
            issued_at(run.auth.verify_id_token(user.id_token)),
        )
        wait_past(issued)
        change(user.uid)
        with pytest.raises(SessionRejectedError) as cookie_refusal:
            run.auth.verify_session_cookie(cookie)
        with pytest.raises(SessionRejectedError) as token_refusal:
            run.auth.verify_id_token(user.id_token)
    return str(cookie_refusal.value), str(token_refusal.value)


def test_l5_revoked_user_is_refused(run: LiveRun) -> None:
    # The change is the app's own logout revocation.
    reasons = _accepted_then_refused(
        run, "revoked", run.auth.revoke_refresh_tokens, {Call.UPDATE: 1}
    )
    assert reasons == ("RevokedSessionCookieError", "RevokedIdTokenError")


def test_l5_disabled_user_is_refused(run: LiveRun) -> None:
    # One more lookup: firebase-admin reads a user back after changing it.
    extra = {Call.UPDATE: 1, Call.LOOKUP: 6}
    reasons = _accepted_then_refused(run, "disabled", run.users.disable, extra)
    assert reasons == ("UserDisabledError", "UserDisabledError")


def test_l5_deleted_user_is_refused(run: LiveRun) -> None:
    reasons = _accepted_then_refused(run, "deleted", run.users.delete, {Call.DELETE: 1})
    assert reasons == ("UserNotFoundError", "UserNotFoundError")
