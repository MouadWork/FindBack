"""Fixtures for the emulator tests (marker ``integration``).

Run them with the existing emulators, which ``firebase.json`` binds to 127.0.0.1
(Firestore for every test, Auth for the session tests since Phase 6):

    firebase emulators:exec --only firestore,auth --project demo-findback-test \
        "python -m uv run --no-sync pytest -m integration"

Safety: the client is built by ``build_client``, which refuses anything but a
loopback emulator and a ``demo-*`` project. Every test starts from an empty
database: the emulator's own reset endpoint is called before each test.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from httpx import Response

from findback_backend.api.container import ServiceContainer
from findback_backend.main import create_app
from findback_backend.repositories.firestore_client import build_client
from findback_backend.security.tokens import TokenSigner
from findback_backend.services.chats import ChatService
from findback_backend.services.claims import ClaimService
from findback_backend.services.items import ItemService
from findback_backend.services.reports import ReportService
from findback_backend.services.search import SearchService
from findback_backend.settings import TEST_PROJECT_ID, Environment
from tests._factories import settings_for
from tests._rule_ids import policy_rule_ids
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER
from tests.fakes.actors import FakeVerifier
from tests.fakes.ai import routers
from tests.fakes.clock import FakeClock

EMULATOR = "http://127.0.0.1:8080"
DOCUMENTS = f"/v1/projects/{TEST_PROJECT_ID}/databases/(default)/documents"
RESET = f"/emulator/v1/projects/{TEST_PROJECT_ID}/databases/(default)/documents"


class ReadAfterWriteError(AssertionError):
    """A transaction read a document after buffering a write (reads must come first)."""


_original_document_get = DocumentReference.get


def _guarded_document_get(self: DocumentReference, *args: Any, **kwargs: Any) -> Any:
    transaction = kwargs.get("transaction")
    if transaction is None and len(args) >= 2:
        transaction = args[1]
    if transaction is not None and transaction._write_pbs:
        raise ReadAfterWriteError(f"read of {self.path} after a write in the same transaction")
    return _original_document_get(self, *args, **kwargs)


@pytest.fixture(autouse=True)
def _reads_before_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every integration test fails if any transaction reads after writing.

    The Firestore SDK does not enforce this order itself (audit finding).
    """
    monkeypatch.setattr(DocumentReference, "get", _guarded_document_get)


@pytest.fixture(scope="session")
def emulator_http() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=EMULATOR, timeout=5.0) as http:
        try:
            http.get("/")
        except httpx.TransportError:
            pytest.fail("the Firestore emulator is not running on 127.0.0.1:8080")
        yield http


@dataclass
class Services:
    client: firestore.Client
    clock: FakeClock
    signer: TokenSigner
    items: ItemService
    claims: ClaimService
    chats: ChatService
    reports: ReportService
    search: SearchService


@pytest.fixture
def db(emulator_env: dict[str, str], emulator_http: httpx.Client) -> Iterator[firestore.Client]:
    del emulator_env  # only needed for its side effect
    emulator_http.delete(RESET).raise_for_status()
    client = build_client(settings_for(Environment.TEST))
    yield client
    client.close()  # type: ignore[no-untyped-call]  # untyped in google-cloud-firestore


@pytest.fixture
def svc(db: firestore.Client) -> Services:
    clock = FakeClock()
    signer = TokenSigner({"k1": b"k" * 32}, "k1", clock=clock)
    return Services(
        client=db,
        clock=clock,
        signer=signer,
        items=ItemService(db, clock, signer),
        claims=ClaimService(db, clock),
        chats=ChatService(db, clock),
        reports=ReportService(db, clock),
        search=SearchService(db, routers()),
    )


@pytest.fixture
def api(svc: Services) -> TestClient:
    """The real app over the emulator, with test-only tokens for three users.

    It shares the emulator client and the fake clock with ``svc``, so a test can
    mix HTTP calls with direct service calls and clock moves.
    """
    settings = settings_for(Environment.TEST)
    container = ServiceContainer(
        settings,
        client_factory=lambda _settings: svc.client,
        clock=svc.clock,
        token_signer=svc.signer,
    )
    app = create_app(
        settings,
        verifier=FakeVerifier([FINDER, CLAIMANT, ATTACKER]),
        services=container,
        token_signer=svc.signer,
    )
    client = TestClient(app)
    client.event_hooks = {"response": [_check_error_response]}
    return client


_RULE_IDS = policy_rule_ids()


def _check_error_response(response: Response) -> None:
    """Every error in the HTTP suite has exactly the documented shape and leaks no rule ID."""
    if response.status_code < 400:
        return
    response.read()
    body = response.json()
    assert set(body) == {"code", "message", "requestId"}, body
    assert body["requestId"] == response.headers["x-request-id"]
    leaked = [rule for rule in _RULE_IDS if rule in response.text]
    assert leaked == [], leaked
