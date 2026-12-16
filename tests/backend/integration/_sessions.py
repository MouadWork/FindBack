"""Helpers for the Phase 6 step 9 tests that use real emulator sessions.

Used only by ``test_auth_6a_checklist.py`` and ``test_api_e2e_sessions.py``; the older
emulator suites keep their own helpers (D9-4). Sessions come from the dev login route,
so every cookie here passed the real chain: fake Google token -> ``signInWithIdp`` on
the Auth emulator -> ``verify_id_token`` -> ``create_session_cookie``.
"""

import time
import uuid
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

import httpx
import httpx2  # TestClient responses; httpx stays for the Auth emulator
import pytest
from fastapi.testclient import TestClient

from findback_backend.settings import TEST_PROJECT_ID
from tests.fakes.actors import CLIENT_HEADERS

AUTH_EMULATOR = "http://127.0.0.1:9099"
ADMIN = {"Authorization": "Bearer owner"}  # the emulator's admin credential
API = "/api/v1"
DEV_LOGIN = API + "/auth/dev/login"
LOGOUT = API + "/auth/logout"
COMPLETE = API + "/auth/logout/complete"
ME = API + "/me"
FRONTEND = "http://localhost:8501"
FORM_TYPE = {"Content-Type": "application/x-www-form-urlencoded"}
SESSION_COOKIE = "findback_session"


@pytest.fixture
def auth_emulator(emulator_env: dict[str, str]) -> Iterator[None]:
    """Empty the Auth emulator's accounts; fails clearly if it isn't running."""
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


def dev_sign_in_response(client: TestClient, name: str, email: str) -> httpx2.Response:
    body = urlencode({"display_name": name, "email": email})
    response: httpx2.Response = client.post(
        DEV_LOGIN, content=body, headers={**FORM_TYPE, "Origin": FRONTEND}
    )
    return response


def dev_sign_in(client: TestClient, name: str, email: str) -> str:
    """Sign in through the dev login route; returns the session cookie's value."""
    response = dev_sign_in_response(client, name, email)
    assert response.status_code == 303, response.text
    assert response.headers["location"] == f"{FRONTEND}/"
    cookie: str = response.cookies[SESSION_COOKIE]
    client.cookies.clear()  # each test decides how the cookie is sent
    return cookie


def next_second() -> None:
    """Wait out the current second (``validSince`` has one-second resolution)."""
    started = int(time.time())
    while int(time.time()) <= started:
        time.sleep(0.05)


def bearer(cookie: str, **extra: str) -> dict[str, str]:
    """What Streamlit sends: the session cookie as a bearer token plus the client header."""
    return {"Authorization": f"Bearer {cookie}", **CLIENT_HEADERS, **extra}


def write_headers(cookie: str) -> dict[str, str]:
    return bearer(cookie, **{"Idempotency-Key": str(uuid.uuid4())})


def send(
    client: TestClient,
    method: str,
    path: str,
    cookie: str,
    *,
    json: Any = None,
    params: Any = None,
) -> httpx2.Response:
    """One API call as the signed-in user; writes get a fresh idempotency key."""
    headers = bearer(cookie) if method == "GET" else write_headers(cookie)
    response: httpx2.Response = client.request(
        method, API + path, json=json, params=params, headers=headers
    )
    return response


def log_out(client: TestClient, cookie: str) -> str:
    response = client.post(LOGOUT, headers=bearer(cookie, Origin=FRONTEND))
    assert response.status_code == 200, response.text
    ticket: str = response.json()["ticket"]
    return ticket


def complete_logout(client: TestClient, ticket: str) -> httpx2.Response:
    response: httpx2.Response = client.get(f"{COMPLETE}?{urlencode({'ticket': ticket})}")
    return response


def clears_session_cookie(response: httpx2.Response) -> bool:
    """True if a ``Set-Cookie`` header deletes the session cookie (empty, Max-Age=0)."""
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        if name.strip() == SESSION_COOKIE:
            value = rest.split(";", 1)[0].strip().strip('"')
            return value == "" and "max-age=0" in header.lower()
    return False
