"""Dev login against the real Auth emulator (Phase 6 step 6, sections 5.5 and 5.6).

Needs ``--only firestore,auth``. The app is built with its defaults: the dev login
runs the production steps 4 to 8 (``FirebaseIdentity`` -> emulator ``signInWithIdp``,
``verify_id_token(check_revoked=True)``, the ``auth_time`` check,
``create_session_cookie``), and the resulting cookie is then accepted by the default
session verifier on ``GET /me``.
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

pytestmark = pytest.mark.integration

AUTH_EMULATOR = "http://127.0.0.1:9099"
ITK = "/identitytoolkit.googleapis.com/v1"
ADMIN = {"Authorization": "Bearer owner"}  # the emulator's admin credential
LOGIN = "/api/v1/auth/dev/login"
ME = "/api/v1/me"
FRONTEND = "http://localhost:8501"
FORM_TYPE = {"Content-Type": "application/x-www-form-urlencoded"}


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

    def by_email(self, email: str) -> dict[str, Any]:
        users: list[dict[str, Any]] = self._admin("lookup", {"email": [email]})["users"]
        (user,) = users
        return user

    def count(self) -> int:
        return len(self._admin("query", {}).get("userInfo", []))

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
def client(accounts: Accounts) -> Iterator[TestClient]:
    del accounts
    with TestClient(
        create_app(settings_for(Environment.TEST)), follow_redirects=False
    ) as test_client:
        yield test_client


def sign_in(client: TestClient, email: str, name: str) -> httpx2.Response:
    body = urlencode({"display_name": name, "email": email})
    response: httpx2.Response = client.post(
        LOGIN, content=body, headers={**FORM_TYPE, "Origin": FRONTEND}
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


def test_dev_login_creates_a_session_the_default_verifier_accepts(
    client: TestClient, accounts: Accounts
) -> None:
    assert client.get(LOGIN).status_code == 200
    cookie = session_of(sign_in(client, "amine@example.edu", "Amine"))
    user = accounts.by_email("amine@example.edu")
    response = me(client, cookie)
    assert response.status_code == 200
    assert response.json() == {"uid": user["localId"], "displayName": "Amine"}
    assert user["providerUserInfo"][0]["providerId"] == "google.com"


def test_session_cookie_is_not_a_raw_id_token(client: TestClient) -> None:
    cookie = session_of(sign_in(client, "amine@example.edu", "Amine"))
    # A session cookie's issuer is session.firebase.google.com; an ID token's is not.
    payload = cookie.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["iss"] == f"https://session.firebase.google.com/{TEST_PROJECT_ID}"


def test_same_email_is_the_same_user_and_another_email_is_not(
    client: TestClient, accounts: Accounts
) -> None:
    first = me(client, session_of(sign_in(client, "amine@example.edu", "Amine"))).json()
    again = me(client, session_of(sign_in(client, "Amine@Example.edu", "Amine"))).json()
    other = me(client, session_of(sign_in(client, "mouad@example.edu", "Mouad"))).json()
    assert first["uid"] == again["uid"]
    assert other["uid"] != first["uid"]
    assert accounts.count() == 2


def test_email_never_becomes_the_display_name(client: TestClient) -> None:
    cookie = session_of(sign_in(client, "amine@example.edu", "amine@example.edu"))
    assert me(client, cookie).json()["displayName"] == "amine"


def test_disabled_user_cannot_sign_in(client: TestClient, accounts: Accounts) -> None:
    session_of(sign_in(client, "amine@example.edu", "Amine"))
    accounts.update(accounts.by_email("amine@example.edu")["localId"], disableUser=True)
    response = sign_in(client, "amine@example.edu", "Amine")
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/?signin=failed"
    assert "set-cookie" not in response.headers


def test_revoked_dev_session_is_refused(client: TestClient, accounts: Accounts) -> None:
    cookie = session_of(sign_in(client, "amine@example.edu", "Amine"))
    signed_in_at = int(time.time())
    assert me(client, cookie).status_code == 200
    while int(time.time()) <= signed_in_at:  # validSince has one-second resolution
        time.sleep(0.05)
    uid = accounts.by_email("amine@example.edu")["localId"]
    accounts.update(uid, validSince=str(int(time.time())))
    assert me(client, cookie).status_code == 401


def test_unreachable_identity_toolkit_is_503_not_a_failed_sign_in(accounts: Accounts) -> None:
    del accounts
    settings = settings_for(Environment.TEST)
    auth = firebase_admin_auth_for(settings)
    unreachable = FirebaseIdentity(
        "http://127.0.0.1:1/identitytoolkit.googleapis.com/v1", "demo-api-key", FRONTEND
    )
    issuer = SessionIssuer(auth, unreachable, ttl_seconds=settings.session_ttl_seconds)
    try:
        app = create_app(settings, session_issuer=issuer)
        with TestClient(app, follow_redirects=False) as client:
            response = sign_in(client, "amine@example.edu", "Amine")
        assert response.status_code == 503
        assert response.json()["code"] == "temporarily_unavailable"
        assert response.headers["retry-after"] == "1"
        assert "set-cookie" not in response.headers
    finally:
        auth.close()
