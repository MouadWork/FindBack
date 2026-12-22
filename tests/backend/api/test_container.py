"""The lazy service container and ``GET /ready`` without Firestore."""

import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from findback_backend import main
from findback_backend.ai.providers.ollama import OllamaProvider
from findback_backend.ai.router import AIProviders
from findback_backend.api.container import READY_PROBE_COLLECTION, ServiceContainer
from findback_backend.auth.sessions import SessionVerifier
from findback_backend.main import create_app
from findback_backend.services.chats import ChatService
from findback_backend.services.claims import ClaimService
from findback_backend.services.items import ItemService
from findback_backend.services.matches import MatchService
from findback_backend.services.reports import ReportService
from findback_backend.services.safety import SafetyService
from findback_backend.services.search import SearchService
from findback_backend.settings import Environment
from tests._factories import settings_for

UNREACHABLE = "127.0.0.1:1"  # loopback port with nothing listening
READY_DEADLINE_SECONDS = 10.0  # the probe's own deadline is 2 s; SDK retries take 300 s


class _Query:
    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.timeout: float | None = None
        self.retry: object = "not passed"

    def limit(self, count: int) -> "_Query":
        assert count == 1
        return self

    def stream(self, retry: object, timeout: float) -> list[Any]:
        self.retry = retry
        self.timeout = timeout
        if self.fail:
            raise RuntimeError("firestore internal detail")
        return []


class _Client:
    def __init__(self, fail: bool = False) -> None:
        self.query = _Query(fail)
        self.collections: list[str] = []
        self.closed = 0

    def collection(self, name: str) -> _Query:
        self.collections.append(name)
        return self.query

    def close(self) -> None:
        self.closed += 1


def _container(client: _Client, builds: list[int]) -> ServiceContainer:
    def factory(_settings: Any) -> firestore.Client:
        builds.append(1)
        return client  # type: ignore[return-value]  # a stand-in client

    return ServiceContainer(settings_for(Environment.PROD), client_factory=factory)


def test_nothing_is_built_until_a_service_is_used() -> None:
    builds: list[int] = []
    container = _container(_Client(), builds)
    assert builds == []
    assert isinstance(container.items, ItemService)
    assert isinstance(container.claims, ClaimService)
    assert isinstance(container.chats, ChatService)
    assert isinstance(container.reports, ReportService)
    assert isinstance(container.search, SearchService)
    assert isinstance(container.matches, MatchService)
    assert isinstance(container.safety, SafetyService)
    assert builds == [1]


def test_no_ai_provider_is_configured_by_default() -> None:
    """Real AI calls need their own approval (Phase 8.6): the app must not make any."""
    providers = ServiceContainer(settings_for(Environment.PROD))._ai._providers
    assert (providers.local, providers.cloud) == (None, None)


def test_a_named_local_model_connects_ollama_and_close_releases_it() -> None:
    settings = settings_for(Environment.PROD).model_copy(
        update={"ollama_text_model": "qwen2.5:1.5b"}
    )
    container = ServiceContainer(settings)
    providers = container._ai._providers
    assert isinstance(providers.local, OllamaProvider)
    assert providers.cloud is None
    assert providers.local.models == ("qwen2.5:1.5b",)
    assert not providers.local._client.is_closed
    container.close()
    assert providers.local._client.is_closed


def test_ai_switched_off_connects_no_local_model() -> None:
    settings = settings_for(Environment.PROD).model_copy(
        update={"ollama_text_model": "qwen2.5:1.5b", "ai_providers_enabled": False}
    )
    assert ServiceContainer(settings)._ai._providers.local is None


def test_providers_passed_in_belong_to_the_caller() -> None:
    provider = OllamaProvider("http://127.0.0.1:11434", text_model="m", vision_model=None)
    container = ServiceContainer(
        settings_for(Environment.PROD), ai_providers=AIProviders(local=provider)
    )
    container.close()
    assert not provider._client.is_closed
    provider.close()


def test_concurrent_first_use_builds_one_client() -> None:
    builds: list[int] = []
    container = _container(_Client(), builds)
    threads = [threading.Thread(target=lambda: container.items) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert builds == [1]


def test_close_closes_the_client_once_and_allows_rebuilding() -> None:
    builds: list[int] = []
    client = _Client()
    container = _container(client, builds)
    container.close()  # nothing built yet: nothing to close
    assert client.closed == 0
    container.ping()
    container.close()
    container.close()
    assert client.closed == 1


def test_ping_is_one_bounded_read() -> None:
    client = _Client()
    _container(client, []).ping()
    assert client.collections == [READY_PROBE_COLLECTION]
    assert client.query.timeout == 2.0
    assert client.query.retry is None  # no SDK retries (audit M1)


@pytest.mark.parametrize(("fail", "status"), [(False, 200), (True, 503)])
def test_ready_reports_firestore_without_details(fail: bool, status: int) -> None:
    container = _container(_Client(fail=fail), [])
    app = create_app(settings_for(Environment.PROD), services=container)
    with TestClient(app) as client:
        response = client.get("/api/v1/ready")
    assert response.status_code == status
    if fail:
        assert response.json()["code"] == "temporarily_unavailable"
        assert response.headers["retry-after"] == "1"
        assert "internal" not in response.text


def test_app_shutdown_leaves_an_injected_container_open() -> None:
    """Services passed to create_app belong to the caller (audit minor 2)."""
    client = _Client()
    container = _container(client, [])
    app = create_app(settings_for(Environment.PROD), services=container)
    with TestClient(app) as test_client:
        assert test_client.get("/api/v1/ready").status_code == 200
    assert client.closed == 0
    container.close()  # the caller closes it
    assert client.closed == 1


def test_app_shutdown_closes_the_container_it_created(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client()
    created: list[ServiceContainer] = []
    signers: list[object] = []

    def make(_settings: Any, *, token_signer: object) -> ServiceContainer:
        signers.append(token_signer)
        container = _container(client, [])
        created.append(container)
        return container

    monkeypatch.setattr(main, "ServiceContainer", make)
    app = create_app(settings_for(Environment.PROD))
    assert app.state.services is created[0]
    assert signers == [app.state.token_signer]  # one signer issues and verifies approvals
    with TestClient(app) as test_client:
        assert test_client.get("/api/v1/ready").status_code == 200
        assert client.closed == 0
    assert client.closed == 1


def test_ready_fails_fast_when_firestore_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real SDK, nothing listening on the loopback port: no 300 s of retries (audit M1)."""
    settings = settings_for(Environment.PROD)  # validated before the SDK variable is set
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", UNREACHABLE)

    def unreachable(_settings: Any) -> firestore.Client:
        credentials = AnonymousCredentials()  # type: ignore[no-untyped-call]  # untyped SDK
        return firestore.Client(project="demo-findback-test", credentials=credentials)

    container = ServiceContainer(settings, client_factory=unreachable)
    app = create_app(settings, services=container)
    outcome: dict[str, Any] = {}

    def call_ready() -> None:
        started = time.monotonic()
        outcome["response"] = TestClient(app).get("/api/v1/ready")
        outcome["seconds"] = time.monotonic() - started

    worker = threading.Thread(target=call_ready, daemon=True)
    worker.start()
    worker.join(READY_DEADLINE_SECONDS)
    container.close()
    assert not worker.is_alive(), "/ready kept waiting on SDK retries"
    response = outcome["response"]
    assert response.status_code == 503
    assert response.json()["code"] == "temporarily_unavailable"
    assert response.headers["retry-after"] == "1"
    assert outcome["seconds"] < READY_DEADLINE_SECONDS


def test_default_app_refuses_a_junk_token_and_has_no_cors() -> None:
    app = create_app(settings_for(Environment.PROD))
    assert isinstance(app.state.verifier, SessionVerifier)
    assert not app.state.verifier.accepts_id_tokens
    assert isinstance(app.state.services, ServiceContainer)
    with TestClient(app) as client:
        preflight = client.options(
            "/api/v1/items",
            headers={
                "Origin": "https://findback.example.edu",
                "Access-Control-Request-Method": "POST",
            },
        )
        response = client.get("/api/v1/me", headers={"Authorization": "Bearer anything"})
    assert response.status_code == 401
    assert "access-control-allow-origin" not in preflight.headers
    assert preflight.status_code == 405
