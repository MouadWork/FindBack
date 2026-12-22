"""``GET /me/export`` and ``POST /me/delete`` over HTTP (amendment AD1), with fakes.

The real deletion against Firestore and Auth emulators is in
``tests/backend/integration/test_account_emulator.py``; these tests pin the route's
order, its confirmation and its failure handling.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import ServiceUnavailable
from httpx2 import Response  # Starlette's TestClient uses httpx2

from findback_backend.auth.logout_tickets import open_logout_ticket
from findback_backend.auth.sessions import AuthUnavailableError
from findback_backend.domain.actor import Actor
from findback_backend.services.account import AccountService, DeletionSummary
from findback_backend.settings import Environment
from findback_contracts.account import AccountExport, ExportedProfile
from tests.backend.api.test_logout import AMINE, COMPLETE, Setup, TicketServices, session_cleared
from tests.fakes.actors import CLIENT_HEADERS, auth_headers
from tests.fakes.firebase import START_MS

EXPORT = "/api/v1/me/export"
DELETE = "/api/v1/me/delete"
CONFIRM = {"confirmation": "DELETE"}


class FakeAccount:
    def __init__(self, firebase_revoked: list[str]) -> None:
        self.revoked_before_delete: list[bool] = []
        self.deleted: list[str] = []
        self.exported: list[str] = []
        self.failure: Exception | None = None
        self._revoked = firebase_revoked

    def export(self, actor: Actor | None) -> AccountExport:
        assert actor is not None
        self.exported.append(actor.uid)
        return AccountExport(
            exported_at=START_MS,
            profile=ExportedProfile(uid=actor.uid, display_name=actor.display_name),
        )

    def delete(self, actor: Actor | None) -> DeletionSummary:
        assert actor is not None
        self.revoked_before_delete.append(actor.uid in self._revoked)
        if self.failure is not None:
            raise self.failure
        self.deleted.append(actor.uid)
        return DeletionSummary(items_deleted=2, chats_closed=1, messages_anonymised=3)


class AccountServices(TicketServices):
    def __init__(self) -> None:
        super().__init__()
        self.fake_account: FakeAccount | None = None

    @property
    def account(self) -> AccountService:
        return self.fake_account  # type: ignore[return-value]


class AccountSetup(Setup):
    def __init__(self, env: Environment) -> None:
        super().__init__(env)
        services = AccountServices()
        services.fake_account = FakeAccount(self.firebase.revoked)
        self.services = services
        self.app.state.services = services

    @property
    def account(self) -> FakeAccount:
        services = self.services
        assert isinstance(services, AccountServices)
        assert services.fake_account is not None
        return services.fake_account


@pytest.fixture
def setup(emulator_env: dict[str, str]) -> AccountSetup:
    del emulator_env
    return AccountSetup(Environment.TEST)


@pytest.fixture
def client(setup: AccountSetup) -> Iterator[TestClient]:
    with TestClient(setup.app, follow_redirects=False) as test_client:
        yield test_client


def delete(client: TestClient, body: object = CONFIRM) -> Response:
    response: Response = client.post(
        DELETE, json=body, headers={**auth_headers(AMINE), **CLIENT_HEADERS}
    )
    return response


def test_export_returns_the_callers_own_data_only(client: TestClient, setup: AccountSetup) -> None:
    response = client.get(EXPORT, headers=auth_headers(AMINE))
    assert response.status_code == 200
    body = response.json()
    assert body["format"] == "findback-account-export"
    assert body["version"] == 1
    assert body["profile"] == {"uid": "u-amine", "displayName": "Amine"}
    assert response.headers["cache-control"] == "no-store"
    assert setup.account.exported == ["u-amine"]


def test_export_and_delete_need_sign_in(client: TestClient, setup: AccountSetup) -> None:
    assert client.get(EXPORT).status_code == 401
    assert client.post(DELETE, json=CONFIRM, headers=CLIENT_HEADERS).status_code == 401
    assert setup.account.exported == []
    assert setup.account.deleted == []
    assert setup.firebase.revoked == []


def test_delete_revokes_then_deletes_data_then_the_sign_in_record(
    client: TestClient, setup: AccountSetup
) -> None:
    response = delete(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert setup.firebase.revoked == ["u-amine"]
    assert setup.account.revoked_before_delete == [True]
    assert setup.account.deleted == ["u-amine"]
    assert setup.firebase.deleted == ["u-amine"]
    assert body["itemsDeleted"] == 2
    assert body["chatsClosed"] == 1
    assert body["messagesAnonymised"] == 3
    assert open_logout_ticket(setup.signer, body["ticket"]).uid == "u-amine"


def test_the_ticket_clears_the_session_cookie(client: TestClient) -> None:
    ticket = delete(client).json()["ticket"]
    response = client.get(f"{COMPLETE}?ticket={ticket}")
    assert response.status_code == 303
    assert session_cleared(response)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"confirmation": "delete"},
        {"confirmation": "DELETE "},
        {"confirmation": " DELETE"},
        {"confirmation": "yes"},
        {"confirmation": True},
        {"confirmation": "DELETE", "extra": 1},
        "DELETE",
    ],
)
def test_only_the_exact_confirmation_word_deletes(
    client: TestClient, setup: AccountSetup, body: object
) -> None:
    response = delete(client, body)
    assert response.status_code == 422
    assert setup.firebase.revoked == []
    assert setup.account.deleted == []
    assert setup.firebase.deleted == []


def test_delete_needs_the_client_header(client: TestClient, setup: AccountSetup) -> None:
    headers = auth_headers(AMINE)
    del headers["X-FindBack-Client"]
    response = client.post(DELETE, json=CONFIRM, headers=headers)
    assert response.status_code == 403
    assert setup.firebase.revoked == []


def test_an_auth_outage_before_revocation_deletes_nothing(
    client: TestClient, setup: AccountSetup
) -> None:
    setup.firebase.revoke_failure = AuthUnavailableError("down")
    response = delete(client)
    assert response.status_code == 503
    assert setup.account.deleted == []
    assert setup.firebase.deleted == []


def test_a_firestore_outage_keeps_the_sign_in_record_for_a_retry(
    client: TestClient, setup: AccountSetup
) -> None:
    setup.account.failure = ServiceUnavailable("firestore down")  # type: ignore[no-untyped-call]
    response = delete(client)
    assert response.status_code == 503
    assert setup.firebase.revoked == ["u-amine"]
    assert setup.firebase.deleted == []  # the user can sign in again and finish it
    assert "firestore down" not in response.text


def test_an_auth_outage_at_the_last_step_is_503(client: TestClient, setup: AccountSetup) -> None:
    setup.firebase.delete_failure = AuthUnavailableError("down")
    response = delete(client)
    assert response.status_code == 503
    assert setup.account.deleted == ["u-amine"]
