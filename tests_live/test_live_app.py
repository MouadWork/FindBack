# ruff: noqa: S101 (assert is how pytest tests are written; see pyproject.toml for tests/)
"""L9: the whole app in ``prod``, with its default wiring, on real Firebase and Firestore.

The app runs in memory, with no listening port. The session doesn't come from Google
sign-in: that, real browser cookies and HTTPS are Phase 6B-2. Creates one user and one
``authTickets`` record. Needs ``FINDBACK_LIVE_ALLOW_WRITES=1``.

Nothing is sent twice. After any failure ``SETTLE_SECONDS`` (15 s) pass before cleanup
starts: a ticket write that timed out may still be carried out by the server, also after
the record was deleted, and would bring it back. Known limit: a write that arrives even
later than cleanup is missed. One harmless record of this run would then remain although
the ledger calls it clean; its ID stays in the ledger file.
"""

import warnings

from google.auth import jwt as google_jwt
from tests_live._guard import SESSION_SECONDS, Call
from tests_live._live_run import (
    BACKEND,
    FRONTEND,
    LiveRun,
    issued_at,
    late_writes_settled,
    live_settings,
    wait_past,
)

from findback_backend.auth.logout_tickets import open_logout_ticket
from findback_backend.main import create_app
from findback_backend.security.hashing import sha256_hex

with warnings.catch_warnings():
    # Starlette prefers httpx2 for its TestClient; pyproject.toml ignores the same notice.
    warnings.filterwarnings("ignore", message="Using `httpx` with `starlette.testclient`")
    from fastapi.testclient import TestClient

API = "/api/v1"
COMPLETE = API + "/auth/logout/complete"
LIMITS = {
    Call.TOKEN: 4,  # the suite's two connections, the app's firebase-admin and Firestore
    Call.LOOKUP: 4,  # before sign-in, GET /me, logout, GET /me again
    Call.SIGN_IN: 1,
    Call.CREATE_COOKIE: 1,
    Call.COOKIE_CERTS: 3,  # normally cached after the first
    Call.UPDATE: 1,
    Call.CREATE_DOCUMENT: 2,
}


def _bearer(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "X-FindBack-Client": "streamlit",
        "Origin": FRONTEND,
    }


def test_l9_session_and_logout_in_production_mode(run: LiveRun) -> None:
    app = create_app(live_settings())
    with (
        late_writes_settled(),
        run.allow(LIMITS, retries=False),
        TestClient(app, base_url=BACKEND, follow_redirects=False) as client,
    ):
        assert client.get(API + "/auth/dev/login").status_code == 404

        user = run.sign_in("app")
        cookie = run.auth.create_session_cookie(user.id_token, SESSION_SECONDS)
        me = client.get(API + "/me", headers=_bearer(cookie))
        assert me.status_code == 200
        assert me.json()["uid"] == user.uid
        assert client.get(API + "/me", headers=_bearer(user.id_token)).status_code == 401

        claims = google_jwt.decode(cookie, verify=False)  # type: ignore[no-untyped-call]
        wait_past(issued_at(claims))
        logout = client.post(API + "/auth/logout", headers=_bearer(cookie))
        assert logout.status_code == 200
        assert client.get(API + "/me", headers=_bearer(cookie)).status_code == 401

        ticket = logout.json()["ticket"]
        document_id = sha256_hex(open_logout_ticket(app.state.token_signer, ticket).token_id)
        run.ledger.plan("document", document_id)
        first = client.get(COMPLETE, params={"ticket": ticket})
        assert first.status_code == 303
        assert first.headers["location"] == f"{FRONTEND}/"
        run.ledger.created("document", document_id)
        cleared = first.headers["set-cookie"].lower()
        assert cleared.startswith('__host-findback_session="";')
        assert "max-age=0" in cleared
        assert "secure" in cleared

        again = client.get(COMPLETE, params={"ticket": ticket})
        assert again.status_code == 303
        assert again.headers["location"] == f"{FRONTEND}/?signout=failed"
        assert "set-cookie" not in again.headers
