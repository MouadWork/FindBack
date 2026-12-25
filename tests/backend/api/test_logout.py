"""Logout over HTTP (api/routers/auth.py, architecture section 5.4), with fakes.

The real chain (firebase-admin revocation, the Firestore ticket record, ``/me`` 401) is
in tests/backend/integration/test_logout_sessions.py.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import ServiceUnavailable
from httpx2 import Response  # Starlette's TestClient uses httpx2

from findback_backend.api.registry import ROUTER_SPECS, public_routes
from findback_backend.auth.google_oauth import new_oauth_start, seal_oauth_start
from findback_backend.auth.logout_tickets import open_logout_ticket
from findback_backend.auth.sessions import AuthUnavailableError, SessionIssuer
from findback_backend.domain.actor import Actor
from findback_backend.main import create_app
from findback_backend.security.tokens import TokenPurpose, TokenSigner
from findback_backend.services.account import AccountService
from findback_backend.services.chats import ChatService
from findback_backend.services.claims import ClaimService
from findback_backend.services.diagnostics import DiagnosticsService
from findback_backend.services.items import ItemService
from findback_backend.services.matches import MatchService
from findback_backend.services.notifications import NotificationService
from findback_backend.services.photos import PhotoService
from findback_backend.services.reports import ReportService
from findback_backend.services.safety import SafetyService
from findback_backend.services.search import SearchService
from findback_backend.settings import EMULATOR_PROFILES, Environment
from findback_contracts.ai import AiFeaturesResponse
from tests._factories import settings_for
from tests.fakes.actors import CLIENT_HEADERS, FakeVerifier, auth_headers
from tests.fakes.clock import FakeClock
from tests.fakes.firebase import START_MS, FakeFirebase

LOGOUT = "/api/v1/auth/logout"
COMPLETE = "/api/v1/auth/logout/complete"
FRONTEND = "http://localhost:8501"
FAILED = f"{FRONTEND}/?signout=failed"
AMINE = Actor.create("u-amine", "Amine")
SIGNING_KEY = b"s" * 32
SECRET_DETAIL = "secret detail from upstream"  # noqa: S105 (not a secret)


class FakeTickets:
    """The ``auth_tickets`` service: a set of used token IDs, like the create-only record."""

    def __init__(self) -> None:
        self.used: set[str] = set()
        self.calls: list[tuple[str, str, int]] = []
        self.failure: Exception | None = None

    def consume(self, token_id: str, uid: str, expires_at: int) -> bool:
        self.calls.append((token_id, uid, expires_at))
        if self.failure is not None:
            raise self.failure
        if token_id in self.used:
            return False
        self.used.add(token_id)
        return True


class TicketServices:
    """``Services`` for the logout routes: only ``auth_tickets`` is ever used."""

    def __init__(self) -> None:
        self.auth_tickets = FakeTickets()

    def _unused(self) -> Any:
        raise AssertionError("not used by logout")

    def ai_features(self) -> AiFeaturesResponse:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def items(self) -> ItemService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def claims(self) -> ClaimService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def chats(self) -> ChatService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def notifications(self) -> NotificationService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def reports(self) -> ReportService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def search(self) -> SearchService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def photos(self) -> PhotoService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def matches(self) -> MatchService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def safety(self) -> SafetyService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def diagnostics(self) -> DiagnosticsService:
        return self._unused()  # type: ignore[no-any-return]

    @property
    def account(self) -> AccountService:
        return self._unused()  # type: ignore[no-any-return]

    def ping(self) -> None:
        self._unused()


class Setup:
    def __init__(self, env: Environment) -> None:
        self.settings = settings_for(env)
        self.clock = FakeClock(START_MS)
        self.signer = TokenSigner({"k1": SIGNING_KEY}, "k1", clock=self.clock)
        self.firebase = FakeFirebase()
        self.services = TicketServices()
        issuer = SessionIssuer(
            self.firebase, self.firebase, ttl_seconds=self.settings.session_ttl_seconds
        )
        self.app = create_app(
            self.settings,
            verifier=FakeVerifier([AMINE]),
            services=self.services,
            session_issuer=issuer,
            token_signer=self.signer,
        )

    @property
    def tickets(self) -> FakeTickets:
        return self.services.auth_tickets


@pytest.fixture
def setup(emulator_env: dict[str, str]) -> Setup:
    del emulator_env
    return Setup(Environment.TEST)


@pytest.fixture
def client(setup: Setup) -> Iterator[TestClient]:
    with TestClient(setup.app, follow_redirects=False) as test_client:
        yield test_client


def logout(client: TestClient, **headers: str) -> Response:
    response: Response = client.post(LOGOUT, headers={**auth_headers(AMINE), **headers})
    return response


def ticket_of(client: TestClient) -> str:
    response = logout(client)
    assert response.status_code == 200, response.text
    ticket: str = response.json()["ticket"]
    return ticket


def complete(client: TestClient, query: str, **headers: str) -> Response:
    response: Response = client.get(f"{COMPLETE}?{query}", headers=headers)
    return response


def session_cleared(response: Response, name: str = "findback_session") -> bool:
    cookies = response.headers.get_list("set-cookie")
    return len(cookies) == 1 and cookies[0].startswith(f"{name}=") and "Max-Age=0" in cookies[0]


def assert_failed(response: Response) -> None:
    assert response.status_code == 303
    assert response.headers["location"] == FAILED
    assert response.headers.get_list("set-cookie") == []  # the cookie is left alone (D8-2)


# --- POST /auth/logout ----------------------------------------------------------------


def test_logout_revokes_first_and_returns_a_sixty_second_ticket(
    client: TestClient, setup: Setup
) -> None:
    response = logout(client)
    assert response.status_code == 200
    assert set(response.json()) == {"ticket"}
    assert setup.firebase.revoked == ["u-amine"]
    ticket = open_logout_ticket(setup.signer, response.json()["ticket"])
    assert ticket.uid == "u-amine"
    assert ticket.expires_at == START_MS // 1000 + 60
    assert response.headers["cache-control"] == "no-store"
    assert setup.tickets.calls == []  # issuing a ticket records nothing


def test_logout_requires_sign_in(client: TestClient, setup: Setup) -> None:
    response = client.post(LOGOUT, headers=CLIENT_HEADERS)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    response = client.post(
        LOGOUT, headers={"Authorization": "Bearer not-a-known-token", **CLIENT_HEADERS}
    )
    assert response.status_code == 401
    assert setup.firebase.revoked == []


def test_logout_requires_the_client_header(client: TestClient, setup: Setup) -> None:
    response = client.post(LOGOUT, headers={"Authorization": auth_headers(AMINE)["Authorization"]})
    assert response.status_code == 403
    assert response.json()["code"] == "client_header_required"
    assert setup.firebase.revoked == []


@pytest.mark.parametrize("header", ["Origin", "Referer"])
def test_logout_from_a_foreign_origin_is_refused(
    client: TestClient, setup: Setup, header: str
) -> None:
    response = logout(client, **{header: "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["code"] == "origin_rejected"
    assert setup.firebase.revoked == []


def test_logout_from_the_frontend_is_accepted(client: TestClient) -> None:
    assert logout(client, Origin=FRONTEND, Referer=f"{FRONTEND}/chats").status_code == 200


def test_revocation_outage_is_503_and_issues_no_ticket(client: TestClient, setup: Setup) -> None:
    setup.firebase.revoke_failure = AuthUnavailableError(SECRET_DETAIL)
    response = logout(client)
    assert response.status_code == 503
    assert response.json()["code"] == "temporarily_unavailable"
    assert response.headers["retry-after"] == "1"
    assert "ticket" not in response.text
    assert SECRET_DETAIL not in response.text


# --- GET /auth/logout/complete ---------------------------------------------------------


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_complete_clears_the_session_cookie_and_redirects(
    env: Environment, request: pytest.FixtureRequest
) -> None:
    if env in EMULATOR_PROFILES:
        request.getfixturevalue("emulator_env")
    setup = Setup(env)
    frontend = setup.settings.effective_frontend_origin
    with TestClient(setup.app, base_url="https://testserver", follow_redirects=False) as client:
        response = complete(client, f"ticket={ticket_of(client)}")
    assert response.status_code == 303
    assert response.headers["location"] == f"{frontend}/"
    name = setup.settings.session_cookie_name
    assert session_cleared(response, name)
    cookie = response.headers["set-cookie"]
    assert ("Secure" in cookie) is (env is Environment.PROD)
    assert "Path=/" in cookie
    assert "Domain" not in cookie
    ((token_id, uid, expires_at),) = setup.tickets.calls
    assert uid == "u-amine"
    assert expires_at == START_MS // 1000 + 60
    assert token_id not in response.text


def test_a_ticket_works_once(client: TestClient, setup: Setup) -> None:
    ticket = ticket_of(client)
    assert session_cleared(complete(client, f"ticket={ticket}"))
    assert_failed(complete(client, f"ticket={ticket}"))
    assert len(setup.tickets.calls) == 2


def test_expired_ticket_is_refused(client: TestClient, setup: Setup) -> None:
    ticket = ticket_of(client)
    setup.clock.advance(60 * 1000)
    assert_failed(complete(client, f"ticket={ticket}"))
    assert setup.tickets.calls == []


def test_ticket_one_millisecond_before_expiry_is_accepted(client: TestClient, setup: Setup) -> None:
    ticket = ticket_of(client)
    setup.clock.advance(60 * 1000 - 1)
    assert session_cleared(complete(client, f"ticket={ticket}"))


@pytest.mark.parametrize(
    "query",
    [
        pytest.param("", id="no ticket"),
        pytest.param("ticket=", id="empty"),
        pytest.param("ticket=garbage", id="garbage"),
        pytest.param("ticket=v1.k1.e30.AAAA", id="malformed"),
    ],
)
def test_bad_tickets_are_refused(client: TestClient, setup: Setup, query: str) -> None:
    assert_failed(complete(client, query))
    assert setup.tickets.calls == []


def test_repeated_ticket_parameter_is_refused(client: TestClient, setup: Setup) -> None:
    ticket = ticket_of(client)
    assert_failed(complete(client, f"ticket={ticket}&ticket={ticket}"))
    assert setup.tickets.calls == []


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(
            lambda: TokenSigner({"k1": b"x" * 32}, "k1").sign(
                TokenPurpose.LOGOUT_TICKET, 60, {"uid": "u-amine"}
            ),
            id="other key",
        ),
        pytest.param(
            lambda: seal_oauth_start(TokenSigner({"k1": SIGNING_KEY}, "k1"), new_oauth_start()),
            id="oauth state cookie",
        ),
        pytest.param(
            lambda: TokenSigner({"k1": SIGNING_KEY}, "k1").sign(
                TokenPurpose.LOGOUT_TICKET, 60, {"uid": "u-amine", "extra": 1}
            ),
            id="unexpected contents",
        ),
    ],
)
def test_forged_tickets_are_refused(client: TestClient, setup: Setup, forge: Any) -> None:
    assert_failed(complete(client, f"ticket={forge()}"))
    assert setup.tickets.calls == []


def test_tampered_ticket_is_refused(client: TestClient, setup: Setup) -> None:
    version, key_id, body, signature = ticket_of(client).split(".")
    flipped = body[:-2] + ("A" if body[-2] != "A" else "B") + body[-1]
    assert_failed(complete(client, f"ticket={version}.{key_id}.{flipped}.{signature}"))
    assert setup.tickets.calls == []


@pytest.mark.parametrize("header", ["Origin", "Referer"])
def test_complete_from_a_foreign_origin_is_refused(
    client: TestClient, setup: Setup, header: str
) -> None:
    ticket = ticket_of(client)
    response = complete(client, f"ticket={ticket}", **{header: "https://evil.example/page"})
    assert response.status_code == 403
    assert response.json()["code"] == "origin_rejected"
    assert response.headers.get_list("set-cookie") == []
    assert setup.tickets.calls == []  # the ticket is not used up by a refused request


@pytest.mark.parametrize(
    "headers",
    [{}, {"Referer": f"{FRONTEND}/settings"}, {"Origin": FRONTEND}],
    ids=["no header", "frontend referer", "frontend origin"],
)
def test_complete_with_no_or_an_allowed_origin_works(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert session_cleared(complete(client, f"ticket={ticket_of(client)}", **headers))


def test_firestore_outage_is_503_and_keeps_the_cookie(client: TestClient, setup: Setup) -> None:
    setup.tickets.failure = ServiceUnavailable(SECRET_DETAIL)  # type: ignore[no-untyped-call]
    response = complete(client, f"ticket={ticket_of(client)}")
    assert response.status_code == 503
    assert response.json()["code"] == "temporarily_unavailable"
    assert response.headers["retry-after"] == "1"
    assert response.headers.get_list("set-cookie") == []
    assert SECRET_DETAIL not in response.text


def test_other_paths_are_not_checked_on_get(client: TestClient) -> None:
    # Only the logout-complete GET is guarded; other public GETs ignore Referer as before.
    response = client.get("/api/v1/health", headers={"Referer": "https://evil.example/"})
    assert response.status_code == 200


# --- routing --------------------------------------------------------------------------


@pytest.mark.parametrize("env", list(Environment), ids=lambda env: env.value)
def test_complete_is_public_and_logout_is_not(env: Environment) -> None:
    routes = public_routes(ROUTER_SPECS, env)
    assert ("GET", COMPLETE) in routes
    assert ("POST", LOGOUT) not in routes
