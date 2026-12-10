"""No telemetry can leave the backend.

FastAPI 0.166 depends on ``opentelemetry-api``. The API package on its own records
to no-op providers. Data can only be exported if (a) the OpenTelemetry SDK and an
exporter are installed and (b) FastAPI's automatic configuration is switched on,
either in code or with ``FASTAPI_OTEL_AUTO_CONFIGURE=true`` plus ``OTEL_*`` endpoint
variables. These tests prove (a) is false and that our app factory overrides (b).

When automatic configuration is on but the exporter packages are missing, FastAPI
raises ``FastAPIError`` internally during startup, catches it, and logs a warning on
the ``fastapi`` logger instead (optional telemetry must not stop the app). That
warning is the observable sign that an export attempt happened.
"""

import importlib.metadata
import importlib.util
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace

from findback_backend.main import TELEMETRY_DISABLED, create_app
from findback_backend.settings import Environment
from tests._factories import settings_for

FORBIDDEN_DISTRIBUTION_PREFIXES = (
    "opentelemetry-sdk",
    "opentelemetry-exporter",
    "opentelemetry-instrumentation",
    "opentelemetry-distro",
    "logfire",
)
AUTO_INSTRUMENTATION_ENTRY_POINT_GROUPS = (
    "opentelemetry_distro",
    "opentelemetry_configurator",
    "opentelemetry_instrumentor",
)
EXPORT_ENV = {
    "FASTAPI_OTEL_AUTO_CONFIGURE": "true",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4318",
}
FASTAPI_LOGGER = "fastapi"
EXPORT_ATTEMPT_LOG = "automatic telemetry configuration failed"
MISSING_EXPORTER_LOG = "requires fastapi[opentelemetry]"


def _normalized(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def test_no_sdk_exporter_or_instrumentation_is_installed() -> None:
    installed = {_normalized(d.metadata["Name"]) for d in importlib.metadata.distributions()}
    offending = sorted(
        name for name in installed if name.startswith(FORBIDDEN_DISTRIBUTION_PREFIXES)
    )
    assert offending == []
    assert importlib.util.find_spec("opentelemetry.sdk") is None
    assert importlib.util.find_spec("opentelemetry.exporter") is None


def test_only_the_api_package_of_opentelemetry_is_installed() -> None:
    installed = {_normalized(d.metadata["Name"]) for d in importlib.metadata.distributions()}
    assert {n for n in installed if n.startswith("opentelemetry")} == {"opentelemetry-api"}


def test_no_auto_instrumentation_entry_points() -> None:
    for group in AUTO_INSTRUMENTATION_ENTRY_POINT_GROUPS:
        assert list(importlib.metadata.entry_points(group=group)) == [], group


def test_app_factory_switches_every_telemetry_signal_off() -> None:
    assert TELEMETRY_DISABLED == {
        "tracing": False,
        "metrics": False,
        "logs": False,
        "operation_spans": False,
        "auto_configure": False,
    }


def test_environment_cannot_turn_exporting_on(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for name, value in EXPORT_ENV.items():
        monkeypatch.setenv(name, value)
    app = create_app(settings_for(Environment.PROD))
    with (
        caplog.at_level(logging.WARNING, logger=FASTAPI_LOGGER),
        TestClient(app) as client,  # runs startup, where auto-configuration would happen
    ):
        assert client.get("/api/v1/health").status_code == 200
    assert EXPORT_ATTEMPT_LOG not in caplog.text  # no export was even attempted
    provider = trace.get_tracer_provider()
    assert type(provider).__module__.startswith("opentelemetry.trace")  # API no-op/proxy only


def test_plain_fastapi_would_try_to_export_under_the_same_environment(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Control test: shows the override in create_app is what keeps exporting off."""
    for name, value in EXPORT_ENV.items():
        monkeypatch.setenv(name, value)
    with caplog.at_level(logging.WARNING, logger=FASTAPI_LOGGER), TestClient(FastAPI()):
        pass
    assert EXPORT_ATTEMPT_LOG in caplog.text
    assert MISSING_EXPORTER_LOG in caplog.text
