"""``GET /diagnostics`` over the real app, without Firestore (decision D9).

Production absence and the sign-in requirement are proven for every environment by the
route-inventory tests (``tests/architecture/test_routes.py``).
"""

import logging
from collections.abc import Callable, Iterator
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from findback_backend.ai.router import AIProviders
from findback_backend.api.container import ServiceContainer
from findback_backend.main import create_app
from findback_backend.settings import Environment, Settings
from tests._factories import PROJECT_BY_ENV, settings_for
from tests.backend.unit.policies._samples import FINDER
from tests.fakes.actors import FakeVerifier, auth_headers
from tests.fakes.ai import DOWN, FakeCloud, FakeLocal

pytestmark = pytest.mark.usefixtures("emulator_env")

PATH = "/api/v1/diagnostics"
DETAIL = "firestore internal detail at 127.0.0.1:8080 for demo-findback-dev"
KEY = "gemini-key-value-never-shown"


class _Query:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    def limit(self, count: int) -> "_Query":
        assert count == 1
        return self

    def stream(self, retry: object, timeout: float) -> list[Any]:
        del retry, timeout
        if self.fail:
            raise RuntimeError(DETAIL)
        return []


class _Client:
    def __init__(self, fail: bool = False) -> None:
        self.query = _Query(fail)

    def collection(self, name: str) -> _Query:
        del name
        return self.query

    def close(self) -> None:
        return None


def app_client(
    settings: Settings, *, fail: bool = False, providers: AIProviders | None = None
) -> TestClient:
    factory: Callable[[Settings], Any] = lambda _settings: _Client(fail)  # noqa: E731
    container = ServiceContainer(
        settings,
        client_factory=factory,
        ai_providers=providers or AIProviders(),
    )
    app = create_app(settings, verifier=FakeVerifier([FINDER]), services=container)
    return TestClient(app)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with app_client(settings_for(Environment.TEST)) as c:
        yield c


def get(client: TestClient) -> httpx2.Response:
    response: httpx2.Response = client.get(PATH, headers=auth_headers(FINDER))
    return response


def test_signed_in_users_get_status_labels_only(client: TestClient) -> None:
    response = get(client)
    assert response.status_code == 200
    assert response.json() == {
        "backend": "ok",
        "firestore": "reachable",
        "localAi": "off",
        "cloudAi": "off",
        "detection": "unavailable",
    }


def test_guests_are_refused(client: TestClient) -> None:
    response = client.get(PATH)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


def test_an_unknown_token_is_refused(client: TestClient) -> None:
    response = client.get(PATH, headers={"Authorization": "Bearer not-a-session"})
    assert response.status_code == 401


def test_firestore_failure_is_a_status_without_details(caplog: pytest.LogCaptureFixture) -> None:
    with (
        caplog.at_level(logging.DEBUG),
        app_client(settings_for(Environment.TEST), fail=True) as client,
    ):
        response = get(client)
    assert response.status_code == 200
    assert response.json()["firestore"] == "unreachable"
    for text in (response.text, caplog.text):
        assert DETAIL not in text
        assert "internal detail" not in text


def test_providers_are_reported_but_never_called() -> None:
    local, cloud = FakeLocal(DOWN), FakeCloud(DOWN)
    with app_client(settings_for(Environment.TEST), providers=AIProviders(local, cloud)) as client:
        body = get(client).json()
    assert (body["localAi"], body["cloudAi"]) == ("available", "available")
    assert local.requests == []
    assert cloud.requests == []


def test_a_configured_but_unbuilt_provider_is_unavailable_and_its_key_stays_hidden(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Dev with a key and a local model named, but no provider built for them."""
    settings = Settings.model_validate(
        {
            "env": "dev",
            "firebase_project_id": PROJECT_BY_ENV[Environment.DEV],
            "firestore_emulator_host": "127.0.0.1:8080",
            "firebase_auth_emulator_host": "127.0.0.1:9099",
            "gemini_api_key": KEY,
            "ollama_text_model": "llama3.2",
        }
    )
    with caplog.at_level(logging.DEBUG), app_client(settings) as client:
        response = get(client)
    body = response.json()
    assert (body["localAi"], body["cloudAi"]) == ("unavailable", "unavailable")
    for value in (KEY, "llama3.2", PROJECT_BY_ENV[Environment.DEV], "127.0.0.1", "9099"):
        assert value not in response.text
        assert KEY not in caplog.text


def test_diagnostics_are_not_rate_limited_like_ai_routes(client: TestClient) -> None:
    """Reading labels costs one Firestore read; the AI limits do not apply."""
    for _ in range(12):
        assert get(client).status_code == 200
