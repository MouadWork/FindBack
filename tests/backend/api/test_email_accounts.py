"""Email and password accounts over HTTP (api/routers/auth_email.py), with fake Firebase parts."""

from collections.abc import Iterator
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2

from findback_backend.api.routers.auth_email import (
    PASSWORDS_DIFFER,
    PER_EMAIL,
    REGISTER_REFUSED,
    RESET_SENT,
    SIGN_IN_REFUSED,
    TOO_MANY,
    UNAVAILABLE,
)
from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionIssuer,
    SessionRejectedError,
    TooManyAttemptsError,
)
from findback_backend.main import create_app
from findback_backend.settings import Environment
from tests._factories import settings_for
from tests.fakes.actors import FakeVerifier
from tests.fakes.clock import FakeClock
from tests.fakes.firebase import COOKIE, START_MS, FakeFirebase

LOGIN, REGISTER, RESET = (f"/api/v1/auth/{name}" for name in ("login", "register", "reset"))
FRONTEND = "https://findback.example.edu"
BACKEND = "https://api.findback.example.edu"
EMAIL, PASSWORD = "amine@example.com", "correct horse"
SIGN_IN = {"email": EMAIL, "password": PASSWORD}
NEW = {"display_name": "Amine", **SIGN_IN, "password_again": PASSWORD}


class FakeIdentity:
    def __init__(self) -> None:
        self.failure: Exception | None = None
        self.mail_failure: Exception | None = None
        self.calls: list[tuple[str, ...]] = []

    def _answer(self, *call: str) -> str:
        self.calls.append(call)
        if self.failure is not None:
            raise self.failure
        return "firebase.id.token"

    def sign_in_with_password(self, email: str, password: str) -> str:
        return self._answer("login", email, password)

    def register(self, email: str, password: str, display_name: str) -> str:
        return self._answer("register", email, password, display_name)

    def send_verification(self, firebase_id_token: str) -> None:
        self.calls.append(("verify", firebase_id_token))
        if self.mail_failure is not None:
            raise self.mail_failure

    def send_password_reset(self, email: str) -> None:
        self._answer("reset", email)


@pytest.fixture
def identity() -> FakeIdentity:
    return FakeIdentity()


@pytest.fixture
def client(identity: FakeIdentity) -> Iterator[TestClient]:
    """The production profile: no emulator, no Google client."""
    settings = settings_for(Environment.PROD).model_copy(
        update={"google_oauth_client_id": None, "google_oauth_client_secret": None}
    )
    firebase = FakeFirebase()
    issuer = SessionIssuer(
        firebase, firebase, ttl_seconds=settings.session_ttl_seconds, clock=FakeClock(START_MS)
    )
    app = create_app(
        settings,
        verifier=FakeVerifier([]),
        session_issuer=issuer,
        email_identity=identity,
    )
    with TestClient(app, base_url=BACKEND, follow_redirects=False) as test_client:
        yield test_client


def post(client: TestClient, path: str, form: dict[str, str], origin: str = BACKEND) -> Response:
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": origin}
    response: Response = client.post(path, content=urlencode(form), headers=headers)
    return response


@pytest.mark.parametrize("path", [LOGIN, REGISTER, RESET])
def test_the_pages_need_no_script_and_offer_no_unconfigured_google(
    client: TestClient, path: str
) -> None:
    page = client.get(path)
    assert page.status_code == 200
    assert "<script" not in page.text
    assert "Continue with Google" not in page.text
    assert "dev/login" not in page.text  # production
    assert "form-action" in page.headers["content-security-policy"]


@pytest.mark.parametrize(("path", "form"), [(LOGIN, SIGN_IN), (REGISTER, NEW)])
def test_a_success_starts_a_secure_session_on_the_frontend(
    client: TestClient, path: str, form: dict[str, str]
) -> None:
    response = post(client, path, form)
    assert (response.status_code, response.headers["location"]) == (303, FRONTEND + "/")
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"__Host-findback_session={COOKIE};")
    for attribute in ("HttpOnly", "Secure", "SameSite=lax"):
        assert attribute.lower() in cookie.lower()


def test_registration_sends_the_verification_email_but_does_not_need_it(
    client: TestClient, identity: FakeIdentity
) -> None:
    identity.mail_failure = AuthUnavailableError("mail")
    assert post(client, REGISTER, NEW).status_code == 303
    assert identity.calls == [
        ("register", EMAIL, PASSWORD, "Amine"),
        ("verify", "firebase.id.token"),
    ]


def test_every_refusal_reads_the_same_and_keeps_the_password_out(
    client: TestClient, identity: FakeIdentity, caplog: pytest.LogCaptureFixture
) -> None:
    pages = []
    for reason in ("EMAIL_NOT_FOUND", "INVALID_PASSWORD", "USER_DISABLED"):
        identity.failure = SessionRejectedError(reason)
        response = post(client, LOGIN, SIGN_IN)
        assert response.status_code == 400
        assert "set-cookie" not in response.headers
        pages.append(response.text)
    assert len(set(pages)) == 1
    assert SIGN_IN_REFUSED in pages[0]
    assert PASSWORD not in pages[0] + caplog.text
    assert EMAIL not in caplog.text


@pytest.mark.parametrize("known", [True, False])
def test_a_reset_never_says_whether_the_account_exists(
    client: TestClient, identity: FakeIdentity, known: bool
) -> None:
    identity.failure = None if known else SessionRejectedError("EMAIL_NOT_FOUND")
    response = post(client, RESET, {"email": EMAIL})
    assert response.status_code == 200
    assert RESET_SENT in response.text
    assert EMAIL not in response.text


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        ({"password": "short", "password_again": "short"}, "Choose a password of 8 to 128"),
        ({"password_again": "another one"}, PASSWORDS_DIFFER),
        ({"email": "not an address"}, "Enter an email address"),
        ({"display_name": "   "}, "Enter a display name"),
    ],
)
def test_a_form_filled_in_wrongly_never_reaches_firebase(
    client: TestClient, identity: FakeIdentity, changed: dict[str, str], message: str
) -> None:
    response = post(client, REGISTER, NEW | changed)
    assert response.status_code == 400
    assert message in response.text
    assert identity.calls == []


def test_the_typed_values_are_escaped(client: TestClient, identity: FakeIdentity) -> None:
    identity.failure = SessionRejectedError("EMAIL_EXISTS")
    response = post(client, REGISTER, NEW | {"display_name": '"><b>x</b>'})
    assert REGISTER_REFUSED in response.text
    assert "<b>x</b>" not in response.text


@pytest.mark.parametrize(
    ("failure", "status", "text"),
    [(TooManyAttemptsError("x"), 429, TOO_MANY), (AuthUnavailableError("x"), 503, UNAVAILABLE)],
)
@pytest.mark.parametrize(("path", "form"), [(LOGIN, SIGN_IN), (RESET, {"email": EMAIL})])
def test_firebase_limits_and_outages_are_told_apart(
    client: TestClient,
    identity: FakeIdentity,
    path: str,
    form: dict[str, str],
    failure: Exception,
    status: int,
    text: str,
) -> None:
    identity.failure = failure
    response = post(client, path, form)
    assert response.status_code == status
    assert text in response.text
    assert response.headers["retry-after"]


def test_attempts_are_limited_per_address(client: TestClient, identity: FakeIdentity) -> None:
    identity.failure = SessionRejectedError("INVALID_PASSWORD")
    for _ in range(PER_EMAIL):
        assert post(client, LOGIN, SIGN_IN).status_code == 400
    assert post(client, LOGIN, SIGN_IN).status_code == 429
    assert len(identity.calls) == PER_EMAIL
    other = {"email": "sara@example.com", "password": PASSWORD}
    assert post(client, LOGIN, other).status_code == 400


@pytest.mark.parametrize("path", [LOGIN, REGISTER, RESET])
@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
def test_another_site_cannot_post_the_forms(
    client: TestClient, identity: FakeIdentity, path: str, origin: str
) -> None:
    assert post(client, path, NEW, origin=origin).status_code == 403
    assert identity.calls == []


def test_an_unknown_or_repeated_field_is_refused(
    client: TestClient, identity: FakeIdentity
) -> None:
    assert post(client, LOGIN, SIGN_IN | {"extra": "1"}).status_code == 400
    assert identity.calls == []
