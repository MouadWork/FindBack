"""Google sign-in against the real Auth emulator (Phase 6 step 7, sections 5.1 and 5.6).

Needs ``--only firestore,auth``. Google itself is the fake from ``tests.fakes`` (P6-12),
which issues the unsigned Google ID token the emulator's ``signInWithIdp`` accepts.
Everything after Google is real: ``FirebaseIdentity`` -> emulator ``signInWithIdp``,
``verify_id_token(check_revoked=True)``, the ``auth_time`` check,
``create_session_cookie``, and the default session verifier on ``GET /me``.
"""

import base64
import json
import time
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

import httpx
import httpx2  # TestClient responses; httpx stays for the Auth emulator
import pytest
from fastapi.testclient import TestClient

from findback_backend.auth.firebase_identity import FirebaseIdentity
from findback_backend.auth.sessions import SessionIssuer, firebase_admin_auth_for
from findback_backend.main import create_app
from findback_backend.settings import TEST_PROJECT_ID, Environment
from tests._factories import settings_for
from tests.fakes.google_oauth import FakeGoogleOAuth, emulator_google_token

pytestmark = pytest.mark.integration

AUTH_EMULATOR = "http://127.0.0.1:9099"
ITK = "/identitytoolkit.googleapis.com/v1"
ADMIN = {"Authorization": "Bearer owner"}  # the emulator's admin credential
START = "/api/v1/auth/google/start"
CALLBACK = "/api/v1/auth/google/callback"
ME = "/api/v1/me"
FRONTEND = "http://localhost:8501"


class Accounts:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def _admin(self, operation: str, body: dict[str, Any]) -> dict[str, Any]:
        response = self.http.post(
            f"{ITK}/projects/{TEST_PROJECT_ID}/accounts:{operation}", headers=ADMIN, json=body
        )
        response.raise_for_status()
        answer: dict[str, Any] = response.json()
        return answer

    def all(self) -> list[dict[str, Any]]:
        users: list[dict[str, Any]] = self._admin("query", {}).get("userInfo", [])
        return users

    def by_uid(self, uid: str) -> dict[str, Any]:
        users: list[dict[str, Any]] = self._admin("lookup", {"localId": [uid]})["users"]
        (user,) = users
        return user

    def update(self, uid: str, **fields: Any) -> None:
        self._admin("update", {"localId": uid, **fields})


@pytest.fixture
def accounts(emulator_env: dict[str, str]) -> Iterator[Accounts]:
    del emulator_env  # settings and firebase-admin read the process environment
    with httpx.Client(base_url=AUTH_EMULATOR, timeout=5.0) as http:
        try:
            reset = http.delete(f"/emulator/v1/projects/{TEST_PROJECT_ID}/accounts", headers=ADMIN)
        except httpx.ConnectError:
            pytest.fail(
                "the Auth emulator is not running on 127.0.0.1:9099 (--only firestore,auth)"
            )
        reset.raise_for_status()
        yield Accounts(http)


@pytest.fixture
def google() -> FakeGoogleOAuth:
    return FakeGoogleOAuth(token_for=emulator_google_token)


@pytest.fixture
def client(accounts: Accounts, google: FakeGoogleOAuth) -> Iterator[TestClient]:
    del accounts
    app = create_app(settings_for(Environment.TEST), google_oauth=google)
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


def sign_in(
    client: TestClient, google: FakeGoogleOAuth, subject: str = "g-1", name: str = "Amine"
) -> httpx2.Response:
    started: httpx2.Response = client.get(START)
    assert started.status_code == 303, started.text
    state, code = google.approve(
        started.headers["location"], subject=subject, email=f"{subject}@example.edu", name=name
    )
    response: httpx2.Response = client.get(
        f"{CALLBACK}?{urlencode({'state': state, 'code': code})}"
    )
    return response


def session_of(response: httpx2.Response) -> str:
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{FRONTEND}/"
    cookie: str = response.cookies["findback_session"]
    return cookie


def me(client: TestClient, cookie: str) -> httpx2.Response:
    response: httpx2.Response = client.get(ME, headers={"Authorization": f"Bearer {cookie}"})
    return response


def test_google_sign_in_creates_a_session_the_default_verifier_accepts(
    client: TestClient, google: FakeGoogleOAuth, accounts: Accounts
) -> None:
    cookie = session_of(sign_in(client, google, subject="g-amine", name="Amine"))
    response = me(client, cookie)
    assert response.status_code == 200
    uid = response.json()["uid"]
    assert response.json() == {"uid": uid, "displayName": "Amine"}
    (provider,) = accounts.by_uid(uid)["providerUserInfo"]
    assert provider["providerId"] == "google.com"
    assert provider["rawId"] == "g-amine"  # the Google subject Firebase linked
    # The cookie is a Firebase session cookie, not a raw ID token.
    payload = cookie.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["iss"] == f"https://session.firebase.google.com/{TEST_PROJECT_ID}"


def test_same_google_subject_is_the_same_user(
    client: TestClient, google: FakeGoogleOAuth, accounts: Accounts
) -> None:
    first = me(client, session_of(sign_in(client, google, subject="g-1"))).json()
    again = me(client, session_of(sign_in(client, google, subject="g-1"))).json()
    other = me(client, session_of(sign_in(client, google, subject="g-2"))).json()
    assert first["uid"] == again["uid"]
    assert other["uid"] != first["uid"]
    assert len(accounts.all()) == 2


def test_wrong_nonce_creates_no_account(
    client: TestClient, google: FakeGoogleOAuth, accounts: Accounts
) -> None:
    google.claims_override = {"nonce": "x" * 43}
    response = sign_in(client, google)
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/?signin=failed"
    assert accounts.all() == []  # refused before Firebase was asked


def test_replayed_callback_is_refused(
    client: TestClient, google: FakeGoogleOAuth, accounts: Accounts
) -> None:
    started = client.get(START)
    state, code = google.approve(started.headers["location"])
    url = f"{CALLBACK}?{urlencode({'state': state, 'code': code})}"
    session_of(client.get(url))
    replay = client.get(url)
    assert replay.headers["location"] == f"{FRONTEND}/?signin=failed"
    assert "findback_session" not in replay.cookies
    assert len(accounts.all()) == 1


def test_disabled_user_cannot_sign_in(
    client: TestClient, google: FakeGoogleOAuth, accounts: Accounts
) -> None:
    uid = me(client, session_of(sign_in(client, google))).json()["uid"]
    accounts.update(uid, disableUser=True)
    response = sign_in(client, google)
    assert response.headers["location"] == f"{FRONTEND}/?signin=failed"
    assert "findback_session" not in response.cookies


def test_revoked_google_session_is_refused(
    client: TestClient, google: FakeGoogleOAuth, accounts: Accounts
) -> None:
    cookie = session_of(sign_in(client, google))
    signed_in_at = int(time.time())
    uid = me(client, cookie).json()["uid"]
    while int(time.time()) <= signed_in_at:  # validSince has one-second resolution
        time.sleep(0.05)
    accounts.update(uid, validSince=str(int(time.time())))
    assert me(client, cookie).status_code == 401


def test_unreachable_identity_toolkit_is_503_and_clears_the_state_cookie(
    accounts: Accounts, google: FakeGoogleOAuth
) -> None:
    del accounts
    settings = settings_for(Environment.TEST)
    auth = firebase_admin_auth_for(settings)
    unreachable = FirebaseIdentity(
        "http://127.0.0.1:1/identitytoolkit.googleapis.com/v1", "demo-api-key", FRONTEND
    )
    issuer = SessionIssuer(auth, unreachable, ttl_seconds=settings.session_ttl_seconds)
    try:
        app = create_app(settings, session_issuer=issuer, google_oauth=google)
        with TestClient(app, follow_redirects=False) as client:
            response = sign_in(client, google)
        assert response.status_code == 503
        assert response.json()["code"] == "temporarily_unavailable"
        assert response.headers["retry-after"] == "1"
        set_cookies = response.headers.get_list("set-cookie")
        assert len(set_cookies) == 1
        assert set_cookies[0].startswith("findback_oauth=")
        assert "Max-Age=0" in set_cookies[0]
    finally:
        auth.close()
