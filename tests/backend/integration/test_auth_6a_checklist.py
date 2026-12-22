"""Section 5.6 (6A) checklist items not yet proven with real emulator sessions.

Needs ``--only firestore,auth``. Every session here comes from the dev login route, so
it passed the real chain on the Auth emulator; the app keeps its default verifier
(firebase-admin, ``check_revoked=True``).

Already covered elsewhere, not repeated here: sign-in and ``/me``
(``test_dev_login_sessions.py``, ``test_google_sign_in_sessions.py``), revoked,
disabled, deleted, expired, forged and foreign-project sessions and the 503 outage
(``test_auth_sessions.py``), logout and ticket reuse (``test_logout_sessions.py``).

The Auth emulator does not check cookie signatures, so nothing here proves signature
verification; ``tests/unit/auth/test_prod_cookie_signature.py`` does, offline.
"""

from collections.abc import Iterator, Mapping
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore

from findback_backend.auth.firebase_identity import FirebaseIdentity
from findback_backend.auth.sessions import (
    SIGN_IN_MAX_AGE_SECONDS,
    FirebaseAdminAuth,
    SessionIssuer,
    firebase_admin_auth_for,
)
from findback_backend.main import create_app
from findback_backend.settings import Environment, Settings
from tests._factories import settings_for
from tests.backend.integration._http import ITEM
from tests.backend.integration._sessions import (
    API,
    FRONTEND,
    ME,
    SESSION_COOKIE,
    auth_emulator,
    bearer,
    dev_sign_in,
    dev_sign_in_response,
    write_headers,
)

pytestmark = pytest.mark.integration
__all__ = ["auth_emulator"]  # the fixture, imported for pytest

ITEMS = API + "/items"


@pytest.fixture
def client(auth_emulator: None, db: firestore.Client) -> Iterator[TestClient]:
    del auth_emulator, db  # both emulators are reset; the app builds its own clients
    with TestClient(create_app(settings_for(Environment.TEST)), follow_redirects=False) as c:
        yield c


def stored_items(db: firestore.Client) -> int:
    return sum(1 for _ in db.collection("items").stream())


# --- sign-in age (section 5.1 step 5), on the real sign-in chain ----------------------


class RecordingAuth:
    """The real ``FirebaseAdminAuth``, recording what the sign-in chain asks of it."""

    def __init__(self, real: FirebaseAdminAuth) -> None:
        self.real = real
        self.id_token_claims: list[Mapping[str, Any]] = []
        self.cookies_created = 0

    @property
    def uses_emulator(self) -> bool:
        return self.real.uses_emulator

    def verify_session_cookie(self, cookie: str) -> Mapping[str, Any]:
        return self.real.verify_session_cookie(cookie)

    def verify_id_token(self, token: str) -> Mapping[str, Any]:
        claims = self.real.verify_id_token(token)
        self.id_token_claims.append(claims)
        return claims

    def create_session_cookie(self, id_token: str, expires_in_seconds: int) -> str:
        self.cookies_created += 1
        return self.real.create_session_cookie(id_token, expires_in_seconds)

    def revoke_refresh_tokens(self, uid: str) -> None:
        self.real.revoke_refresh_tokens(uid)

    def delete_user(self, uid: str) -> None:
        self.real.delete_user(uid)


class AfterSignIn:
    """A server clock set ``seconds`` after the ``auth_time`` Firebase just issued.

    The issuer reads the clock right after ``verify_id_token``, so anchoring to the
    recorded claim makes the age exact, whatever the request's latency.
    """

    def __init__(self, auth: RecordingAuth, seconds: int) -> None:
        self.auth = auth
        self.seconds = seconds

    def now_ms(self) -> int:
        auth_time: int = self.auth.id_token_claims[-1]["auth_time"]
        return (auth_time + self.seconds) * 1000


@pytest.fixture
def recording(auth_emulator: None, db: firestore.Client) -> Iterator[RecordingAuth]:
    del auth_emulator, db
    real = firebase_admin_auth_for(settings_for(Environment.TEST))
    try:
        yield RecordingAuth(real)
    finally:
        real.close()


def app_with_clock(settings: Settings, auth: RecordingAuth, seconds: int) -> TestClient:
    issuer = SessionIssuer(
        auth,
        FirebaseIdentity.from_settings(settings),
        ttl_seconds=settings.session_ttl_seconds,
        clock=AfterSignIn(auth, seconds),
    )
    return TestClient(create_app(settings, session_issuer=issuer), follow_redirects=False)


def test_sign_in_older_than_five_minutes_issues_no_session(recording: RecordingAuth) -> None:
    settings = settings_for(Environment.TEST)
    with app_with_clock(settings, recording, SIGN_IN_MAX_AGE_SECONDS + 1) as client:
        response = dev_sign_in_response(client, "Amine", "amine@example.edu")
        assert response.status_code == 303
        assert response.headers["location"] == f"{FRONTEND}/?signin=failed"
        assert SESSION_COOKIE not in response.cookies
        assert not any(
            h.startswith(SESSION_COOKIE + "=") for h in response.headers.get_list("set-cookie")
        )
    assert len(recording.id_token_claims) == 1  # Firebase did answer with a real token
    assert recording.cookies_created == 0  # and no session cookie was ever created


def test_sign_in_exactly_five_minutes_old_is_accepted(recording: RecordingAuth) -> None:
    settings = settings_for(Environment.TEST)
    with app_with_clock(settings, recording, SIGN_IN_MAX_AGE_SECONDS) as client:
        cookie = dev_sign_in(client, "Amine", "amine@example.edu")
        assert recording.cookies_created == 1
        me = client.get(ME, headers=bearer(cookie))
        assert me.status_code == 200, me.text
        assert me.json()["displayName"] == "Amine"


# --- write guards with a real session (section 5.3) -----------------------------------


def test_real_session_write_without_the_client_header_is_refused(
    client: TestClient, db: firestore.Client
) -> None:
    cookie = dev_sign_in(client, "Amine", "amine@example.edu")
    headers = write_headers(cookie)
    del headers["X-FindBack-Client"]
    response = client.post(ITEMS, json=ITEM, headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == "client_header_required"
    assert stored_items(db) == 0


@pytest.mark.parametrize("header", ["Origin", "Referer"])
def test_real_session_write_from_a_foreign_page_is_refused(
    client: TestClient, db: firestore.Client, header: str
) -> None:
    cookie = dev_sign_in(client, "Amine", "amine@example.edu")
    foreign = "https://evil.example" if header == "Origin" else "https://evil.example/page"
    response = client.post(ITEMS, json=ITEM, headers={**write_headers(cookie), header: foreign})
    assert response.status_code == 403
    assert response.json()["code"] == "origin_rejected"
    assert stored_items(db) == 0


def test_real_session_write_with_the_guards_satisfied_is_stored(
    client: TestClient, db: firestore.Client
) -> None:
    """The control case for the two refusals above: same session, same body."""
    cookie = dev_sign_in(client, "Amine", "amine@example.edu")
    headers = {**write_headers(cookie), "Origin": FRONTEND}
    response = client.post(ITEMS, json=ITEM, headers=headers)
    assert response.status_code == 201, response.text
    assert stored_items(db) == 1


# --- the cookie value works only as a bearer token (section 5.2) ----------------------


def test_set_cookie_value_works_as_a_bearer_token(client: TestClient) -> None:
    cookie = dev_sign_in(client, "Amine", "amine@example.edu")
    response = client.get(ME, headers=bearer(cookie))
    assert response.status_code == 200, response.text
    assert response.json()["displayName"] == "Amine"


def test_set_cookie_value_sent_back_as_a_cookie_does_not_authenticate(
    client: TestClient,
) -> None:
    """The browser's own cookie jar, exactly as the dev login set it, is not enough."""
    response = dev_sign_in_response(client, "Amine", "amine@example.edu")
    assert response.status_code == 303
    assert client.cookies.get(SESSION_COOKIE)  # the jar kept the Set-Cookie value
    me = client.get(ME, headers={"X-FindBack-Client": "streamlit"})
    assert me.status_code == 401
    assert me.json()["code"] == "unauthenticated"
