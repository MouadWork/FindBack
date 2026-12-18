"""Session verification over HTTP: refusals are 401, Auth outages are 503 (P6-9)."""

from collections.abc import Mapping
from typing import Any

import pytest
from fastapi.testclient import TestClient

from findback_backend.auth.sessions import (
    AuthUnavailableError,
    SessionRejectedError,
    SessionVerifier,
)
from findback_backend.main import create_app
from findback_backend.settings import Environment
from tests._factories import settings_for
from tests.fakes.actors import CLIENT_HEADERS
from tests.fakes.clock import FakeClock

START_MS = 1_800_000_000_000
NOW = START_MS // 1000
TOKEN = "aaaa.bbbb.cccc"  # noqa: S105 (a JWT-shaped test value, not a secret)
VALID = {"uid": "u1", "sub": "u1", "name": "Amine", "auth_time": NOW, "iat": NOW, "exp": NOW + 60}


class OneAnswer:
    """A ``FirebaseAuth`` that gives the same answer to every call."""

    def __init__(self, answer: Mapping[str, Any] | Exception) -> None:
        self.answer = answer
        self.calls = 0

    def _reply(self) -> Mapping[str, Any]:
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def verify_session_cookie(self, cookie: str) -> Mapping[str, Any]:
        del cookie
        return self._reply()

    def verify_id_token(self, token: str) -> Mapping[str, Any]:
        del token
        return self._reply()

    @property
    def uses_emulator(self) -> bool:
        return False

    def create_session_cookie(self, id_token: str, expires_in_seconds: int) -> str:
        del id_token, expires_in_seconds
        raise AssertionError("no session is created by a data request")

    def revoke_refresh_tokens(self, uid: str) -> None:
        raise AssertionError(f"no session is revoked by a data request: {uid}")

    def delete_user(self, uid: str) -> None:
        raise AssertionError(f"no user is deleted by a data request: {uid}")


def client_for(answer: Mapping[str, Any] | Exception) -> tuple[TestClient, OneAnswer]:
    auth = OneAnswer(answer)
    verifier = SessionVerifier(auth, clock=FakeClock(START_MS))
    return TestClient(create_app(settings_for(Environment.PROD), verifier=verifier)), auth


def bearer(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_valid_session_reaches_the_route() -> None:
    client, _ = client_for(VALID)
    response = client.get("/api/v1/me", headers=bearer())
    assert (response.status_code, response.json()) == (200, {"uid": "u1", "displayName": "Amine"})


@pytest.mark.parametrize(
    "answer",
    [
        SessionRejectedError("RevokedSessionCookieError"),
        SessionRejectedError("UserDisabledError"),
        SessionRejectedError("UserNotFoundError"),
        {**VALID, "exp": NOW},  # expired, though Firebase (emulator) accepted it
    ],
    ids=["revoked", "disabled", "deleted", "expired"],
)
def test_refused_sessions_get_401(answer: Mapping[str, Any] | Exception) -> None:
    client, auth = client_for(answer)
    response = client.get("/api/v1/me", headers=bearer())
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["code"] == "unauthenticated"
    assert "retry-after" not in response.headers
    assert auth.calls == 1


def test_auth_outage_gets_503_with_retry_after() -> None:
    client, _ = client_for(AuthUnavailableError("CertificateFetchError"))
    response = client.get("/api/v1/me", headers=bearer())
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    body = response.json()
    assert set(body) == {"code", "message", "requestId"}
    assert body["code"] == "temporarily_unavailable"
    assert "CertificateFetchError" not in response.text
    assert TOKEN not in response.text
    assert "www-authenticate" not in response.headers


def test_auth_outage_wins_over_a_malformed_body() -> None:
    # Authentication runs before the body is parsed (P5-4), so an outage is 503, not 422.
    client, _ = client_for(AuthUnavailableError("UnavailableError"))
    response = client.post(
        "/api/v1/items",
        headers={**bearer(), **CLIENT_HEADERS, "Content-Type": "application/json"},
        content=b"{not json",
    )
    assert response.status_code == 503


def test_junk_token_is_401_without_asking_firebase() -> None:
    client, auth = client_for(AuthUnavailableError("would be an outage"))
    response = client.get("/api/v1/me", headers=bearer("anything"))
    assert response.status_code == 401
    assert auth.calls == 0


def test_public_routes_never_ask_firebase() -> None:
    client, auth = client_for(AuthUnavailableError("down"))
    assert client.get("/api/v1/health", headers=bearer()).status_code == 200
    assert auth.calls == 0
