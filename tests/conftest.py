"""Shared test configuration: network guard and environment isolation.

Network guard, two layers:
1. pytest-socket (``--allow-hosts=127.0.0.1,::1`` in pyproject.toml) blocks every
   socket connection to a non-loopback address.
2. tests/_network_guard.py blocks DNS lookups of anything except loopback names.
"""

import os

import pytest

from tests import _network_guard

# Variables that could point tests at real services or credentials. They are removed
# for every test, so a developer's shell configuration can never leak in.
SENSITIVE_ENV_PREFIXES = ("FINDBACK_", "OTEL_", "FASTAPI_OTEL_")
SENSITIVE_ENV_NAMES = frozenset(
    {
        "FIRESTORE_EMULATOR_HOST",
        "FIREBASE_AUTH_EMULATOR_HOST",
        "FIREBASE_STORAGE_EMULATOR_HOST",
        "FIREBASE_DATABASE_EMULATOR_HOST",
        "FIREBASE_EMULATOR_HUB",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_CLOUD_PROJECT",
        "GCLOUD_PROJECT",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        # SDK settings that steer google-genai (endpoint, client, replay, certificates).
        "GOOGLE_GEMINI_BASE_URL",
        "GOOGLE_VERTEX_BASE_URL",
        "GOOGLE_GENAI_API_VERSION",
        "GOOGLE_GENAI_HTTP_CLIENT",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_GENAI_USE_ENTERPRISE",
        "GOOGLE_GENAI_CLIENT_MODE",
        "GOOGLE_GENAI_REPLAYS_DIRECTORY",
        "GOOGLE_GENAI_REPLAY_ID",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "OLLAMA_HOST",
    }
)

EMULATOR_ENV = {
    "FIRESTORE_EMULATOR_HOST": "127.0.0.1:8080",
    "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099",
}


def pytest_configure(config: pytest.Config) -> None:  # noqa: ARG001 (pytest hook signature)
    _network_guard.install()


def pytest_unconfigure(config: pytest.Config) -> None:  # noqa: ARG001 (pytest hook signature)
    _network_guard.uninstall()


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name in SENSITIVE_ENV_NAMES or name.upper().startswith(SENSITIVE_ENV_PREFIXES):
            monkeypatch.delenv(name, raising=False)
    return


@pytest.fixture
def emulator_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Set the emulator variables exactly as a dev/test process would have them."""
    for name, value in EMULATOR_ENV.items():
        monkeypatch.setenv(name, value)
    return dict(EMULATOR_ENV)
