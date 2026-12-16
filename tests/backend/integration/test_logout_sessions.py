"""Logout against the real emulators (Phase 6 step 8, sections 5.4 and 5.6).

Needs ``--only firestore,auth``. The app runs with its defaults: firebase-admin's
``revoke_refresh_tokens`` against the Auth emulator, and the single-use ticket record
in the Firestore emulator (``authTickets``, create-only).

``validSince`` has one-second resolution: a session created in the same second as the
revocation survives it (a documented limitation). Every test therefore waits for the
next second after signing in, before logging out.
"""

import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlencode

import httpx
import httpx2  # TestClient responses; httpx stays for the Auth emulator
import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore

from findback_backend.api.container import ServiceContainer
from findback_backend.auth.firebase_identity import FirebaseIdentity
from findback_backend.auth.logout_tickets import open_logout_ticket
from findback_backend.auth.sessions import (
    SessionIssuer,
    firebase_admin_auth_for,
    session_verifier_for,
)
from findback_backend.main import create_app
from findback_backend.security.hashing import sha256_hex
from findback_backend.security.tokens import TokenSigner
from findback_backend.settings import AUTH_EMULATOR_VAR, TEST_PROJECT_ID, Environment
from tests._factories import settings_for
from tests.fakes.actors import CLIENT_HEADERS
from tests.fakes.google_oauth import FakeGoogleOAuth, emulator_google_token

pytestmark = pytest.mark.integration

AUTH_EMULATOR = "http://127.0.0.1:9099"
ADMIN = {"Authorization": "Bearer owner"}  # the emulator's admin credential
DEV_LOGIN = "/api/v1/auth/dev/login"
LOGOUT = "/api/v1/auth/logout"
COMPLETE = "/api/v1/auth/logout/complete"
ME = "/api/v1/me"
FRONTEND = "http://localhost:8501"
FORM_TYPE = {"Content-Type": "application/x-www-form-urlencoded"}
SIGNING_KEY = b"integration-signing-key-0123456789"


@pytest.fixture
def auth_emulator(emulator_env: dict[str, str]) -> Iterator[None]:
    del emulator_env
    with httpx.Client(base_url=AUTH_EMULATOR, timeout=5.0) as http:
        try:
            reset = http.delete(f"/emulator/v1/projects/{TEST_PROJECT_ID}/accounts", headers=ADMIN)
        except httpx.ConnectError:
            pytest.fail(
                "the Auth emulator is not running on 127.0.0.1:9099 (--only firestore,auth)"
            )
        reset.raise_for_status()
        yield


@pytest.fixture
def signer() -> TokenSigner:
    return TokenSigner({"k1": SIGNING_KEY}, "k1")


@pytest.fixture
def app_client(
    auth_emulator: None, db: firestore.Client, signer: TokenSigner
) -> Iterator[TestClient]:
    del auth_emulator, db  # both emulators are reset; the app builds its own clients
    app = create_app(settings_for(Environment.TEST), token_signer=signer)
    with TestClient(app, follow_redirects=False) as client:
        yield client


def dev_sign_in(client: TestClient, email: str = "amine@example.edu") -> str:
    body = urlencode({"display_name": "Amine", "email": email})
    response = client.post(DEV_LOGIN, content=body, headers={**FORM_TYPE, "Origin": FRONTEND})
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{FRONTEND}/"
    cookie: str = response.cookies["findback_session"]
    return cookie


def next_second() -> None:
    """Wait out the second of the last sign-in (``validSince`` resolution)."""
    started = int(time.time())
    while int(time.time()) <= started:
        time.sleep(0.05)


def bearer(cookie: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {cookie}", **CLIENT_HEADERS}


def me_status(client: TestClient, cookie: str) -> int:
    status: int = client.get(ME, headers=bearer(cookie)).status_code
    return status


def log_out(client: TestClient, cookie: str) -> str:
    response = client.post(LOGOUT, headers={**bearer(cookie), "Origin": FRONTEND})
    assert response.status_code == 200, response.text
    ticket: str = response.json()["ticket"]
    return ticket


def complete(client: TestClient, ticket: str) -> httpx2.Response:
    response: httpx2.Response = client.get(f"{COMPLETE}?{urlencode({'ticket': ticket})}")
    return response


def records(db: firestore.Client) -> list[tuple[str, dict[str, Any]]]:
    found = []
    for snapshot in db.collection("authTickets").stream():
        data = snapshot.to_dict()
        assert data is not None
        found.append((snapshot.id, data))
    return found


def test_logout_revokes_the_session_and_complete_clears_the_cookie(
    app_client: TestClient, db: firestore.Client, signer: TokenSigner
) -> None:
    cookie = dev_sign_in(app_client)
    assert me_status(app_client, cookie) == 200
    next_second()
    ticket = log_out(app_client, cookie)
    assert me_status(app_client, cookie) == 401  # the next API call fails (section 5.6)
    assert records(db) == []  # issuing a ticket records nothing

    response = complete(app_client, ticket)
    assert response.status_code == 303
    assert response.headers["location"] == f"{FRONTEND}/"
    (set_cookie,) = response.headers.get_list("set-cookie")
    assert set_cookie.startswith("findback_session=")
    assert "Max-Age=0" in set_cookie

    opened = open_logout_ticket(signer, ticket)
    ((document_id, data),) = records(db)
    assert document_id == sha256_hex(opened.token_id)
    assert set(data) == {"uid", "expiresAt", "consumedAt"}
    assert data["uid"] == opened.uid
    assert int(data["expiresAt"].timestamp()) == opened.expires_at
    stored = repr(data) + document_id
    assert opened.token_id not in stored  # the raw random ID is never stored
    assert ticket not in stored


def test_reused_ticket_is_refused(app_client: TestClient, db: firestore.Client) -> None:
    cookie = dev_sign_in(app_client)
    next_second()
    ticket = log_out(app_client, cookie)
    assert complete(app_client, ticket).headers["location"] == f"{FRONTEND}/"
    reused = complete(app_client, ticket)
    assert reused.status_code == 303
    assert reused.headers["location"] == f"{FRONTEND}/?signout=failed"
    assert reused.headers.get_list("set-cookie") == []
    assert len(records(db)) == 1


def test_concurrent_uses_of_one_ticket_succeed_exactly_once_over_http(
    app_client: TestClient, db: firestore.Client
) -> None:
    cookie = dev_sign_in(app_client)
    next_second()
    ticket = log_out(app_client, cookie)
    workers = 8
    barrier = threading.Barrier(workers)

    def attempt(_: int) -> str:
        barrier.wait()
        return str(complete(app_client, ticket).headers["location"])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(attempt, range(workers)))
    assert outcomes.count(f"{FRONTEND}/") == 1
    assert outcomes.count(f"{FRONTEND}/?signout=failed") == workers - 1
    assert len(records(db)) == 1


def test_concurrent_consumption_in_the_service_succeeds_exactly_once(
    db: firestore.Client,
) -> None:
    tickets = ServiceContainer(
        settings_for(Environment.TEST), client_factory=lambda _settings: db
    ).auth_tickets
    workers = 12
    barrier = threading.Barrier(workers)

    def consume(_: int) -> bool:
        barrier.wait()
        return tickets.consume("the-same-random-token-id", "u1", int(time.time()) + 60)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(consume, range(workers)))
    assert results.count(True) == 1
    assert results.count(False) == workers - 1
    assert len(records(db)) == 1


def test_logout_ends_every_session_of_the_user(app_client: TestClient) -> None:
    laptop = dev_sign_in(app_client)
    phone = dev_sign_in(app_client)
    other_user = dev_sign_in(app_client, "mouad@example.edu")
    next_second()
    log_out(app_client, laptop)
    assert me_status(app_client, laptop) == 401
    assert me_status(app_client, phone) == 401  # all devices (A1)
    assert me_status(app_client, other_user) == 200


def test_logout_after_google_sign_in(auth_emulator: None, db: firestore.Client) -> None:
    del auth_emulator, db
    google = FakeGoogleOAuth(token_for=emulator_google_token)
    app = create_app(settings_for(Environment.TEST), google_oauth=google)
    with TestClient(app, follow_redirects=False) as client:
        state, code = google.approve(client.get("/api/v1/auth/google/start").headers["location"])
        signed_in = client.get(
            f"/api/v1/auth/google/callback?{urlencode({'state': state, 'code': code})}"
        )
        cookie = signed_in.cookies["findback_session"]
        assert me_status(client, cookie) == 200
        next_second()
        ticket = log_out(client, cookie)
        assert me_status(client, cookie) == 401
        assert complete(client, ticket).headers["location"] == f"{FRONTEND}/"


def test_revocation_outage_is_503_and_issues_no_ticket(
    auth_emulator: None, db: firestore.Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    del auth_emulator, db
    settings = settings_for(Environment.TEST)  # validated before the variable changes
    working = firebase_admin_auth_for(settings)
    broken = firebase_admin_auth_for(settings)
    issuer = SessionIssuer(
        working, FirebaseIdentity.from_settings(settings), ttl_seconds=settings.session_ttl_seconds
    )
    app = create_app(
        settings, verifier=session_verifier_for(settings, working), session_issuer=issuer
    )
    closers: list[Callable[[], None]] = [working.close, broken.close]
    try:
        with TestClient(app, follow_redirects=False) as client:
            cookie = dev_sign_in(client)  # the working adapter connects now
            # The broken adapter connects on first use, to a closed port.
            monkeypatch.setenv(AUTH_EMULATOR_VAR, "127.0.0.1:1")
            app.state.session_issuer = SessionIssuer(
                broken,
                FirebaseIdentity.from_settings(settings),
                ttl_seconds=settings.session_ttl_seconds,
            )
            response = client.post(LOGOUT, headers={**bearer(cookie), "Origin": FRONTEND})
            assert response.status_code == 503
            assert response.json()["code"] == "temporarily_unavailable"
            assert "ticket" not in response.text
            monkeypatch.setenv(AUTH_EMULATOR_VAR, "127.0.0.1:9099")
            assert me_status(client, cookie) == 200  # nothing was revoked
    finally:
        for close in closers:
            close()
