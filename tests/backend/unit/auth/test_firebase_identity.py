"""signInWithIdp over REST (auth/firebase_identity.py), with a mock transport (offline)."""

import json
from collections.abc import Callable
from urllib.parse import parse_qs

import httpx
import pytest

from findback_backend.auth.firebase_identity import (
    API_KEY_HEADER,
    PRODUCTION_BASE_URL,
    SIGN_IN_TIMEOUT_SECONDS,
    FirebaseIdentity,
)
from findback_backend.auth.sessions import AuthUnavailableError, SessionRejectedError
from findback_backend.settings import Environment
from tests._factories import settings_for

BASE = "http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1"
GOOGLE_TOKEN = "google.id.token"  # noqa: S105 (a JWT-shaped test value, not a secret)
FIREBASE_TOKEN = "firebase.id.token"  # noqa: S105 (a JWT-shaped test value, not a secret)
SECRET_DETAIL = "INVALID_IDP_RESPONSE : secret detail from Firebase"  # noqa: S105 (not a secret)

Handler = Callable[[httpx.Request], httpx.Response]


class Recorded:
    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def identity_with(handler: Handler) -> tuple[FirebaseIdentity, Recorded]:
    recorded = Recorded(handler)
    identity = FirebaseIdentity(
        BASE, "demo-api-key", "http://localhost:8000", transport=httpx.MockTransport(recorded)
    )
    return identity, recorded


def answer(status: int, body: object = None, *, text: str | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=body)

    return handler


def test_sign_in_returns_the_firebase_id_token() -> None:
    identity, recorded = identity_with(answer(200, {"idToken": FIREBASE_TOKEN, "x": 1}))
    assert identity.sign_in_with_google(GOOGLE_TOKEN) == FIREBASE_TOKEN
    (request,) = recorded.requests
    assert request.method == "POST"
    assert str(request.url) == f"{BASE}/accounts:signInWithIdp"  # no key in the URL
    assert request.headers[API_KEY_HEADER] == "demo-api-key"
    body = json.loads(request.content)
    assert body == {
        "postBody": body["postBody"],
        "requestUri": "http://localhost:8000",
        "returnSecureToken": True,
        "returnIdpCredential": False,
    }
    assert parse_qs(body["postBody"]) == {"id_token": [GOOGLE_TOKEN], "providerId": ["google.com"]}


def test_every_request_has_an_explicit_timeout() -> None:
    seen: list[dict[str, float | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, json={"idToken": FIREBASE_TOKEN})

    identity, _ = identity_with(handler)
    identity.sign_in_with_google(GOOGLE_TOKEN)
    assert seen == [dict.fromkeys(("connect", "read", "write", "pool"), SIGN_IN_TIMEOUT_SECONDS)]


def test_firebase_refusing_the_identity_is_a_rejection() -> None:
    identity, _ = identity_with(answer(400, {"error": {"message": SECRET_DETAIL}}))
    with pytest.raises(SessionRejectedError) as info:
        identity.sign_in_with_google(GOOGLE_TOKEN)
    assert "secret" not in str(info.value)
    assert info.value.__cause__ is None


@pytest.mark.parametrize("status", [301, 302, 401, 403, 404, 408, 429, 500, 502, 503])
def test_other_statuses_are_unavailable(status: int) -> None:
    identity, recorded = identity_with(answer(status, {"error": {"message": SECRET_DETAIL}}))
    with pytest.raises(AuthUnavailableError) as info:
        identity.sign_in_with_google(GOOGLE_TOKEN)
    assert "secret" not in str(info.value)
    assert len(recorded.requests) == 1  # redirects are never followed


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("broken"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_transport_failures_are_unavailable(error: httpx.HTTPError) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        raise error

    identity, _ = identity_with(handler)
    with pytest.raises(AuthUnavailableError) as info:
        identity.sign_in_with_google(GOOGLE_TOKEN)
    assert info.value.__cause__ is None


@pytest.mark.parametrize(
    "handler",
    [
        answer(200, text="not json"),
        answer(200, ["idToken"]),
        answer(200, {}),
        answer(200, {"idToken": None}),
        answer(200, {"idToken": 42}),
        answer(200, {"idToken": "not-a-token"}),
        answer(200, {"idToken": "a.b.c d"}),
    ],
)
def test_unexpected_answers_are_unavailable(handler: Handler) -> None:
    identity, _ = identity_with(handler)
    with pytest.raises(AuthUnavailableError):
        identity.sign_in_with_google(GOOGLE_TOKEN)


def test_an_api_key_is_required() -> None:
    with pytest.raises(ValueError, match="API key"):
        FirebaseIdentity(BASE, "", "http://localhost:8000")


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("env", [Environment.DEV, Environment.TEST])
def test_emulator_profiles_call_the_loopback_emulator(env: Environment) -> None:
    identity = FirebaseIdentity.from_settings(settings_for(env))
    assert identity._url == f"{BASE}/accounts:signInWithIdp"
    assert identity._api_key == "demo-api-key"
    assert identity._request_uri == "http://localhost:8000"


def test_production_calls_google_with_the_configured_key_and_url() -> None:
    identity = FirebaseIdentity.from_settings(settings_for(Environment.PROD))
    assert identity._url == f"{PRODUCTION_BASE_URL}/accounts:signInWithIdp"
    assert identity._api_key == "web-api-key-value"
    assert identity._request_uri == "https://api.findback.example.edu"
