"""Session verification against the real Auth emulator (Phase 6 step 5, section 5.6).

Needs the Auth emulator as well as Firestore:
``firebase emulators:exec --only firestore,auth --project demo-findback-test ...``.

Users sign in with an unsigned fake Google token through ``signInWithIdp`` (only the
emulator accepts it), and session cookies are made with the emulator's REST API, so
these tests do not depend on the step 6 sign-in code. Every check goes through the
app's *default* verifier: firebase-admin with ``check_revoked=True``.
"""

import base64
import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
import httpx2  # TestClient responses; httpx stays for the Auth emulator
import pytest
from fastapi.testclient import TestClient

from findback_backend.auth.sessions import FirebaseAdminAuth, SessionVerifier
from findback_backend.main import create_app
from findback_backend.settings import AUTH_EMULATOR_VAR, TEST_PROJECT_ID, Environment
from tests._factories import settings_for

pytestmark = pytest.mark.integration

AUTH_EMULATOR = "http://127.0.0.1:9099"
ITK = "/identitytoolkit.googleapis.com/v1"
ADMIN = {"Authorization": "Bearer owner"}  # the emulator's admin credential
ME = "/api/v1/me"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _claims(token: str) -> dict[str, Any]:
    part = token.split(".")[1]
    decoded: dict[str, Any] = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    return decoded


def forge(token: str, **changes: Any) -> str:
    """The same token with edited claims and the original (empty) signature."""
    header, _, signature = token.split(".")
    claims = {**_claims(token), **changes}
    return f"{header}.{_b64(json.dumps(claims).encode())}.{signature}"


class AuthEmulator:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def sign_in(self, google_sub: str, name: str) -> tuple[str, str]:
        """(uid, Firebase ID token) for a Google user, created on first sign-in."""
        now = int(time.time())
        google_token = ".".join(
            [
                _b64(b'{"alg":"none","typ":"JWT"}'),
                _b64(
                    json.dumps(
                        {
                            "iss": "https://accounts.google.com",
                            "aud": "findback-dev-client",
                            "sub": google_sub,
                            "email": f"{google_sub}@example.edu",
                            "email_verified": True,
                            "name": name,
                            "iat": now,
                            "exp": now + 3600,
                        }
                    ).encode()
                ),
                "",
            ]
        )
        response = self.http.post(
            f"{ITK}/accounts:signInWithIdp?key=fake-api-key",
            json={
                "postBody": f"id_token={google_token}&providerId=google.com",
                "requestUri": "http://localhost",
                "returnSecureToken": True,
            },
        )
        response.raise_for_status()
        body = response.json()
        return body["localId"], body["idToken"]

    def session_cookie(self, id_token: str) -> str:
        response = self.http.post(
            f"{ITK}/projects/{TEST_PROJECT_ID}:createSessionCookie",
            headers=ADMIN,
            json={"idToken": id_token, "validDuration": "3600"},
        )
        response.raise_for_status()
        cookie: str = response.json()["sessionCookie"]
        return cookie

    def update(self, uid: str, **fields: Any) -> None:
        response = self.http.post(
            f"{ITK}/projects/{TEST_PROJECT_ID}/accounts:update",
            headers=ADMIN,
            json={"localId": uid, **fields},
        )
        response.raise_for_status()

    def revoke(self, uid: str, cookie: str) -> None:
        """What ``revoke_refresh_tokens`` does. ``validSince`` has one-second resolution,
        and a session from the same second still counts as valid, so wait it out.

        firebase-admin compares ``validSince`` with the cookie's own ``iat``, which can be
        a second later than the sign-in (``auth_time``)."""
        created_at: int = _claims(cookie)["iat"]
        while int(time.time()) <= created_at:
            time.sleep(0.05)
        self.update(uid, validSince=str(int(time.time())))

    def delete(self, uid: str) -> None:
        response = self.http.post(
            f"{ITK}/projects/{TEST_PROJECT_ID}/accounts:delete",
            headers=ADMIN,
            json={"localId": uid},
        )
        response.raise_for_status()


@pytest.fixture
def emulator(emulator_env: dict[str, str]) -> Iterator[AuthEmulator]:
    del emulator_env  # the app's settings and firebase-admin read the process environment
    with httpx.Client(base_url=AUTH_EMULATOR, timeout=5.0) as http:
        try:
            reset = http.delete(f"/emulator/v1/projects/{TEST_PROJECT_ID}/accounts", headers=ADMIN)
        except httpx.ConnectError:
            pytest.fail(
                "the Auth emulator is not running on 127.0.0.1:9099 (--only firestore,auth)"
            )
        reset.raise_for_status()
        yield AuthEmulator(http)


@pytest.fixture
def client(emulator: AuthEmulator) -> Iterator[TestClient]:
    """The app with its *default* verifier, as in production but against the emulator."""
    del emulator
    with TestClient(create_app(settings_for(Environment.TEST))) as test_client:
        yield test_client


def me(client: TestClient, token: str) -> httpx2.Response:
    response: httpx2.Response = client.get(ME, headers={"Authorization": f"Bearer {token}"})
    return response


# --- accepted -------------------------------------------------------------------------


def test_session_cookie_signs_the_user_in(emulator: AuthEmulator, client: TestClient) -> None:
    uid, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    response = me(client, cookie)
    assert (response.status_code, response.json()) == (200, {"uid": uid, "displayName": "Amine"})


def test_display_name_from_google_never_shows_an_email(
    emulator: AuthEmulator, client: TestClient
) -> None:
    _, id_token = emulator.sign_in("google-mouad", "mouad@example.edu")
    assert me(client, emulator.session_cookie(id_token)).json()["displayName"] == "mouad"


def test_raw_id_token_is_accepted_in_test(emulator: AuthEmulator, client: TestClient) -> None:
    uid, id_token = emulator.sign_in("google-amine", "Amine")
    assert me(client, id_token).json()["uid"] == uid


def test_raw_id_token_is_refused_when_not_enabled(emulator: AuthEmulator) -> None:
    _, id_token = emulator.sign_in("google-amine", "Amine")
    adapter = FirebaseAdminAuth(TEST_PROJECT_ID, uses_emulator=True)
    strict = SessionVerifier(adapter, accept_id_tokens=False)
    try:
        app = create_app(settings_for(Environment.TEST), verifier=strict)
        with TestClient(app) as strict_client:
            assert me(strict_client, id_token).status_code == 401
            cookie = emulator.session_cookie(id_token)
            assert me(strict_client, cookie).status_code == 200
    finally:
        adapter.close()


# --- refused: revocation, disabled and deleted users ----------------------------------


def test_revoked_session_is_refused_and_a_new_sign_in_works(
    emulator: AuthEmulator, client: TestClient
) -> None:
    uid, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    assert me(client, cookie).status_code == 200
    emulator.revoke(uid, cookie)
    assert me(client, cookie).status_code == 401
    assert me(client, id_token).status_code == 401
    _, fresh_token = emulator.sign_in("google-amine", "Amine")
    assert me(client, emulator.session_cookie(fresh_token)).status_code == 200


def test_disabled_user_is_refused_until_re_enabled(
    emulator: AuthEmulator, client: TestClient
) -> None:
    uid, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    emulator.update(uid, disableUser=True)
    response = me(client, cookie)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    emulator.update(uid, disableUser=False)
    assert me(client, cookie).status_code == 200


def test_deleted_user_is_refused(emulator: AuthEmulator, client: TestClient) -> None:
    uid, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    emulator.delete(uid)
    assert me(client, cookie).status_code == 401


# --- refused: what the emulator itself does not check ---------------------------------


def test_expired_cookie_is_refused_although_the_emulator_accepts_it(
    emulator: AuthEmulator, client: TestClient
) -> None:
    _, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    expired = forge(cookie, exp=int(time.time()) - 10)
    adapter = FirebaseAdminAuth(TEST_PROJECT_ID, uses_emulator=True)
    try:
        # The emulator path of firebase-admin returns the expired claims as they are ...
        assert adapter.verify_session_cookie(expired)["exp"] < time.time()
    finally:
        adapter.close()
    # ... so the app's own claim check is what refuses it.
    assert me(client, expired).status_code == 401


def test_forged_cookie_for_an_unknown_user_is_refused(
    emulator: AuthEmulator, client: TestClient
) -> None:
    _, id_token = emulator.sign_in("google-amine", "Amine")
    forged = forge(emulator.session_cookie(id_token), sub="no-such-user", user_id="no-such-user")
    assert me(client, forged).status_code == 401


def test_cookie_for_another_project_is_refused(emulator: AuthEmulator, client: TestClient) -> None:
    _, id_token = emulator.sign_in("google-amine", "Amine")
    other = forge(
        emulator.session_cookie(id_token),
        aud="demo-other",
        iss="https://session.firebase.google.com/demo-other",
    )
    assert me(client, other).status_code == 401


def test_session_cookie_in_the_cookie_header_is_ignored(
    emulator: AuthEmulator, client: TestClient
) -> None:
    _, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    client.cookies.set("findback_session", cookie)
    assert client.get(ME).status_code == 401


# --- outage ---------------------------------------------------------------------------


def test_unreachable_auth_service_is_503_not_401(
    emulator: AuthEmulator, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, id_token = emulator.sign_in("google-amine", "Amine")
    cookie = emulator.session_cookie(id_token)
    settings = settings_for(Environment.TEST)
    # After startup, point firebase-admin at a loopback port where nothing listens.
    monkeypatch.setenv(AUTH_EMULATOR_VAR, "127.0.0.1:1")
    with TestClient(create_app(settings)) as down:
        started = time.monotonic()
        response = me(down, cookie)
        elapsed = time.monotonic() - started
    assert response.status_code == 503
    assert response.headers["retry-after"] == "1"
    assert response.json()["code"] == "temporarily_unavailable"
    assert elapsed < 15
