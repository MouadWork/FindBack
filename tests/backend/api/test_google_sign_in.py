"""Google sign-in over HTTP (api/routers/auth.py) with a fake Google and a fake Firebase.

The real Firebase chain (emulator ``signInWithIdp``, firebase-admin, ``/me``) is in
tests/backend/integration/test_google_sign_in_sessions.py; the real Google client's
checks are unit-tested in tests/backend/unit/auth/test_google_oauth.py.
"""

from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2

from findback_backend.api.registry import API_PREFIX, ROUTER_SPECS, public_routes
from findback_backend.api.routers import auth as auth_router
from findback_backend.auth.google_oauth import (
    AUTHORIZATION_ENDPOINT,
    CALLBACK_PATH,
    GoogleSignInRejectedError,
    OAuthStart,
    open_oauth_start,
    pkce_challenge,
    seal_oauth_start,
)
from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionIssuer,
    SessionRejectedError,
)
from findback_backend.main import create_app
from findback_backend.security.tokens import TokenPurpose, TokenSigner
from findback_backend.settings import Environment
from tests._factories import settings_for
from tests.fakes.actors import FakeVerifier
from tests.fakes.clock import FakeClock
from tests.fakes.firebase import COOKIE, NOW, START_MS, FakeFirebase
from tests.fakes.google_oauth import FAKE_AUTHORIZATION_URL, FakeGoogleOAuth

START = "/api/v1/auth/google/start"
CALLBACK = "/api/v1/auth/google/callback"
FRONTEND = "http://localhost:8501"
FAILED = f"{FRONTEND}/?signin=failed"
SIGNING_KEY = b"s" * 32
SECRET_DETAIL = "secret detail from upstream"  # noqa: S105 (not a secret)


class Setup:
    def __init__(self, env: Environment, *, firebase: FakeFirebase | None = None) -> None:
        self.settings = settings_for(env)
        self.clock = FakeClock(START_MS)
        self.signer = TokenSigner({"k1": SIGNING_KEY}, "k1", clock=self.clock)
        self.firebase = firebase or FakeFirebase()
        self.google = FakeGoogleOAuth()
        issuer = SessionIssuer(
            self.firebase,
            self.firebase,
            ttl_seconds=self.settings.session_ttl_seconds,
            clock=FakeClock(START_MS),
        )
        self.app = create_app(
            self.settings,
            verifier=FakeVerifier([]),
            session_issuer=issuer,
            token_signer=self.signer,
            google_oauth=self.google,
        )


@pytest.fixture
def setup(emulator_env: dict[str, str]) -> Setup:
    del emulator_env
    return Setup(Environment.TEST)


@pytest.fixture
def client(setup: Setup) -> Iterator[TestClient]:
    with TestClient(setup.app, follow_redirects=False) as test_client:
        yield test_client


def start(client: TestClient) -> Response:
    response: Response = client.get(START)
    assert response.status_code == 303
    return response


def callback(client: TestClient, **params: str) -> Response:
    response: Response = client.get(f"{CALLBACK}?{urlencode(params)}")
    return response


def approved_callback(client: TestClient, google: FakeGoogleOAuth) -> Response:
    state, code = google.approve(start(client).headers["location"])
    return callback(client, state=state, code=code)


def set_cookies(response: Response) -> list[str]:
    return response.headers.get_list("set-cookie")


def oauth_cookie_cleared(response: Response) -> bool:
    return any(
        header.startswith('findback_oauth="";') or header.startswith("findback_oauth=;")
        for header in set_cookies(response)
    ) and all("Max-Age=0" in h for h in set_cookies(response) if h.startswith("findback_oauth"))


def assert_failed(response: Response, setup: Setup) -> None:
    assert response.status_code == 303
    assert response.headers["location"] == FAILED
    assert not any(h.startswith("findback_session=") for h in set_cookies(response))
    assert oauth_cookie_cleared(response)
    assert setup.firebase.created == []


# --- start ----------------------------------------------------------------------------


def test_start_redirects_to_google_with_state_nonce_and_pkce(
    client: TestClient, setup: Setup
) -> None:
    response = start(client)
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == FAKE_AUTHORIZATION_URL
    query = {name: values[0] for name, values in parse_qs(location.query).items()}
    (cookie,) = set_cookies(response)
    name, _, rest = cookie.partition("=")
    value = rest.split(";", 1)[0]
    assert name == "findback_oauth"
    for attribute in ("HttpOnly", "SameSite=lax", "Path=/api/v1/auth", "Max-Age=600"):
        assert attribute.lower() in cookie.lower()
    assert "secure" not in cookie.lower()  # test profile: plain http
    sealed = open_oauth_start(setup.signer, value)
    assert query["state"] == sealed.state
    assert query["nonce"] == sealed.nonce
    assert query["code_challenge"] == pkce_challenge(sealed.code_verifier)
    assert sealed.code_verifier not in response.headers["location"]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_every_start_is_a_new_sign_in(client: TestClient, setup: Setup) -> None:
    first, second = start(client), start(client)
    assert first.headers["location"] != second.headers["location"]
    assert len(setup.google.started) == 2
    assert setup.firebase.google_tokens == []  # start changes no server state


def test_prod_start_uses_the_real_google_endpoint_and_a_secure_cookie() -> None:
    settings = settings_for(Environment.PROD)
    app = create_app(settings, verifier=FakeVerifier([]), session_issuer=SessionIssuer(
        FakeFirebase(), FakeFirebase(), ttl_seconds=settings.session_ttl_seconds
    ))  # fmt: skip
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
        response = start(client)
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == AUTHORIZATION_ENDPOINT
    query = parse_qs(location.query)
    assert query["redirect_uri"] == ["https://api.findback.example.edu" + CALLBACK_PATH]
    assert "client_secret" not in query
    (cookie,) = set_cookies(response)
    assert cookie.startswith("findback_oauth=")
    assert "secure" in cookie.lower()
    assert "path=/api/v1/auth" in cookie.lower()


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", [Environment.DEV, Environment.TEST])
@pytest.mark.parametrize("path", [START, f"{CALLBACK}?state=s&code=c"])
def test_without_a_google_client_sign_in_is_unavailable(env: Environment, path: str) -> None:
    app = create_app(settings_for(env), verifier=FakeVerifier([]))
    with TestClient(app, follow_redirects=False) as client:
        client.cookies.set("findback_oauth", "anything", path="/api/v1/auth")
        response = client.get(path)
    assert response.status_code == 503
    assert response.json()["code"] == "oauth_unavailable"
    assert "retry-after" not in response.headers  # configuration, not an outage
    assert set_cookies(response) == []


# --- callback: success ----------------------------------------------------------------


def test_callback_signs_in_and_redirects_to_the_frontend(client: TestClient, setup: Setup) -> None:
    response = approved_callback(client, setup.google)
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/"
    session = [h for h in set_cookies(response) if h.startswith("findback_session=")]
    assert len(session) == 1
    assert session[0].startswith(f"findback_session={COOKIE};")
    assert oauth_cookie_cleared(response)
    (code, verifier), = setup.google.exchanges  # fmt: skip
    assert code == "code-1"
    assert len(verifier) == 43
    (google_token,) = setup.firebase.google_tokens
    assert google_token.startswith("fake-google.")
    assert setup.firebase.created == [("firebase.id.token", setup.settings.session_ttl_seconds)]


# --- callback: refusals ---------------------------------------------------------------


def test_callback_replay_is_refused(client: TestClient, setup: Setup) -> None:
    state, code = setup.google.approve(start(client).headers["location"])
    sealed = client.cookies.get("findback_oauth")
    assert callback(client, state=state, code=code).headers["location"] == f"{FRONTEND}/"
    assert client.cookies.get("findback_oauth") is None  # deleted by the first callback
    setup.firebase.created.clear()
    assert_failed(callback(client, state=state, code=code), setup)
    # Even with the old cookie put back, the code works only once at Google.
    assert sealed is not None
    client.cookies.set("findback_oauth", sealed, path="/api/v1/auth")
    assert_failed(callback(client, state=state, code=code), setup)


def test_state_from_another_sign_in_is_refused(client: TestClient, setup: Setup) -> None:
    first_state, first_code = setup.google.approve(start(client).headers["location"])
    second_state, second_code = setup.google.approve(start(client).headers["location"])
    # Two tabs: the second start replaced the cookie, so the first callback fails...
    assert_failed(callback(client, state=first_state, code=first_code), setup)
    assert setup.google.exchanges == []
    # ... and so does the second, because the first callback deleted the cookie.
    assert_failed(callback(client, state=second_state, code=second_code), setup)


def test_the_latest_tab_signs_in(client: TestClient, setup: Setup) -> None:
    start(client)
    response = approved_callback(client, setup.google)
    assert response.headers["location"] == f"{FRONTEND}/"


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"code": "<code>"}, id="no state"),
        pytest.param({"state": "<state>"}, id="no code"),
        pytest.param({"state": "<state>", "code": ""}, id="empty code"),
        pytest.param({"state": "x" * 43, "code": "<code>"}, id="wrong state"),
        pytest.param({"state": "<state-1>", "code": "<code>"}, id="short state"),
        pytest.param({"state": "x" * 5000, "code": "<code>"}, id="long state"),
        pytest.param(
            {"state": "<state>", "code": "<code>", "error": "access_denied"},
            id="google error",
        ),
        pytest.param({"error": "access_denied"}, id="cancelled"),
        pytest.param({"state": "<state>", "code": "c" * 2049}, id="long code"),
        pytest.param({"state": "<state>", "code": "c\u00e9"}, id="non-ASCII code"),
        pytest.param({"state": "<state>", "code": "c\nd"}, id="control in code"),
    ],
)
def test_bad_callback_parameters_are_refused(client: TestClient, setup: Setup, params: Any) -> None:
    state, code = setup.google.approve(start(client).headers["location"])
    filled = {
        name: value.replace("<state-1>", state[:-1])
        .replace("<state>", state)
        .replace("<code>", code)
        for name, value in params.items()
    }
    assert_failed(callback(client, **filled), setup)
    assert setup.google.exchanges == []


@pytest.mark.parametrize("name", ["state", "code", "error"])
def test_repeated_callback_parameters_are_refused(
    client: TestClient, setup: Setup, name: str
) -> None:
    state, code = setup.google.approve(start(client).headers["location"])
    values = {"state": state, "code": code, "error": "x"}
    query = urlencode({"state": state, "code": code}) + "&" + urlencode({name: values[name]})
    assert_failed(client.get(f"{CALLBACK}?{query}"), setup)
    assert setup.google.exchanges == []


def test_callback_without_the_state_cookie_is_refused(client: TestClient, setup: Setup) -> None:
    state, code = setup.google.approve(start(client).headers["location"])
    client.cookies.clear()
    assert_failed(callback(client, state=state, code=code), setup)
    assert setup.google.exchanges == []


def test_expired_state_cookie_is_refused(client: TestClient, setup: Setup) -> None:
    state, code = setup.google.approve(start(client).headers["location"])
    setup.clock.advance(600 * 1000)
    assert_failed(callback(client, state=state, code=code), setup)


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(
            lambda start: seal_oauth_start(TokenSigner({"k1": b"x" * 32}, "k1"), start),
            id="other key",
        ),
        pytest.param(
            lambda start: TokenSigner({"k1": SIGNING_KEY}, "k1").sign(
                TokenPurpose.LOGOUT_TICKET,
                60,
                {"state": start.state, "nonce": start.nonce, "verifier": start.code_verifier},
            ),
            id="other purpose",
        ),
        pytest.param(lambda _start: "v1.k1.e30.AAAA", id="garbage"),
    ],
)
def test_forged_state_cookie_is_refused(client: TestClient, setup: Setup, forge: Any) -> None:
    # An attacker who knows state, nonce and verifier still cannot sign the cookie.
    forged_start = OAuthStart(state="a" * 43, nonce="b" * 43, code_verifier="c" * 43)
    client.cookies.set("findback_oauth", forge(forged_start), path="/api/v1/auth")
    assert_failed(callback(client, state="a" * 43, code="code"), setup)


@pytest.mark.parametrize("nonce", ["x" * 43, None])
def test_wrong_or_missing_nonce_is_refused(
    client: TestClient, setup: Setup, nonce: str | None
) -> None:
    setup.google.claims_override = {"nonce": nonce}
    assert_failed(approved_callback(client, setup.google), setup)
    assert setup.firebase.google_tokens == []


@pytest.mark.parametrize(
    "where", ["exchange", "verify"], ids=["code exchange refused", "token refused"]
)
def test_google_refusals_redirect(client: TestClient, setup: Setup, where: str) -> None:
    failure = GoogleSignInRejectedError(SECRET_DETAIL)
    if where == "exchange":
        setup.google.exchange_failure = failure
    else:
        setup.google.verify_failure = failure
    response = approved_callback(client, setup.google)
    assert_failed(response, setup)
    assert SECRET_DETAIL not in response.text
    assert setup.firebase.google_tokens == []


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize(
    "firebase",
    [
        pytest.param(FakeFirebase(SessionRejectedError(SECRET_DETAIL)), id="disabled user"),
        pytest.param(FakeFirebase(auth_time=NOW - 301), id="stale auth_time (D7-3)"),
    ],
)
def test_firebase_refusals_redirect(firebase: FakeFirebase) -> None:
    setup = Setup(Environment.TEST, firebase=firebase)
    with TestClient(setup.app, follow_redirects=False) as client:
        response = approved_callback(client, setup.google)
    assert_failed(response, setup)
    assert SECRET_DETAIL not in response.text
    assert len(firebase.google_tokens) == 1


# --- callback: outages ----------------------------------------------------------------


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("where", ["exchange", "verify", "firebase"])
def test_outages_are_503_and_still_clear_the_state_cookie(where: str) -> None:
    failure = AuthUnavailableError(SECRET_DETAIL)
    setup = Setup(Environment.TEST, firebase=FakeFirebase(failure) if where == "firebase" else None)
    if where == "exchange":
        setup.google.exchange_failure = failure
    elif where == "verify":
        setup.google.verify_failure = failure
    with TestClient(setup.app, follow_redirects=False) as client:
        response = approved_callback(client, setup.google)
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "temporarily_unavailable"
    assert body["requestId"] == response.headers["x-request-id"]
    assert response.headers["retry-after"] == "1"
    assert SECRET_DETAIL not in response.text
    assert oauth_cookie_cleared(response)
    assert not any(h.startswith("findback_session=") for h in set_cookies(response))


# --- routing --------------------------------------------------------------------------


def test_callback_path_matches_the_mounted_route() -> None:
    paths = {route.path for route in auth_router.router.routes if isinstance(route, APIRoute)}
    assert API_PREFIX + "/auth/google/callback" == CALLBACK_PATH
    assert paths == {
        "/auth/google/start",
        "/auth/google/callback",
        "/auth/logout",
        "/auth/logout/complete",
    }


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_google_routes_are_public_gets_in_every_environment(env: Environment) -> None:
    routes = public_routes(ROUTER_SPECS, env)
    assert ("GET", START) in routes
    assert ("GET", CALLBACK) in routes
    assert ("POST", START) not in routes
    assert ("POST", CALLBACK) not in routes


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_google_routes_only_answer_get(client: TestClient, method: str) -> None:
    response = client.request(method, CALLBACK, headers={"X-FindBack-Client": "streamlit"})
    assert response.status_code in {401, 405}
