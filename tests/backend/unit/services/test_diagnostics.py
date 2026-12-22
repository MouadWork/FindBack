"""Development diagnostics service (decision D9): status labels from configuration only."""

import logging
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from findback_backend.ai.router import AIProviders
from findback_backend.api.container import ServiceContainer
from findback_backend.services.diagnostics import (
    DiagnosticsService,
    cloud_ai_configured,
    detector_status,
    local_ai_configured,
    provider_status,
)
from findback_backend.settings import Environment, Settings
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.null import NullDetector, NullReason
from findback_contracts.detections import DetectionResult
from findback_contracts.enums import DetectorStatus, FirestoreStatus, ProviderStatus
from tests._factories import PROJECT_BY_ENV

pytestmark = pytest.mark.usefixtures("emulator_env")

DETAIL = "connect failed: demo-findback-dev at 127.0.0.1:8080"
KEY = "gemini-key-value-never-shown"
SHA = "ab" * 32


def settings(env: Environment = Environment.DEV, **values: Any) -> Settings:
    """Explicit values only (no environment or .env)."""
    base = {
        "env": env.value,
        "firebase_project_id": PROJECT_BY_ENV[env],
        "firestore_emulator_host": "127.0.0.1:8080",
        "firebase_auth_emulator_host": "127.0.0.1:9099",
    }
    return Settings.model_validate(base | values)


def ok() -> None:
    return None


def down() -> None:
    raise RuntimeError(DETAIL)


def service(
    config: Settings | None = None,
    *,
    local: bool = False,
    cloud: bool = False,
    ping: Any = ok,
) -> DiagnosticsService:
    return DiagnosticsService(
        config or settings(),
        local_ai_built=local,
        cloud_ai_built=cloud,
        ping=ping,
        detector=NullDetector(NullReason.DISABLED),
    )


# --- Provider status ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("configured", "built", "expected"),
    [
        (False, False, ProviderStatus.OFF),
        (True, False, ProviderStatus.UNAVAILABLE),
        (True, True, ProviderStatus.AVAILABLE),
        (False, True, ProviderStatus.AVAILABLE),  # tests pass fake providers directly
    ],
)
def test_provider_status(configured: bool, built: bool, expected: ProviderStatus) -> None:
    assert provider_status(configured=configured, built=built) is expected


def test_nothing_is_configured_by_default() -> None:
    for env in (Environment.DEV, Environment.TEST):
        assert not local_ai_configured(settings(env))
        assert not cloud_ai_configured(settings(env))


def test_a_named_local_model_counts_as_configured() -> None:
    assert local_ai_configured(settings(ollama_text_model="llama3.2"))
    assert local_ai_configured(settings(ollama_vision_model="llava"))
    assert not local_ai_configured(
        settings(ollama_text_model="llama3.2", ai_providers_enabled=False)
    )


def test_a_gemini_key_counts_as_configured_unless_blank_or_switched_off() -> None:
    assert cloud_ai_configured(settings(gemini_api_key=KEY))
    assert not cloud_ai_configured(settings(gemini_api_key="   "))
    assert not cloud_ai_configured(settings(gemini_api_key=KEY, ai_providers_enabled=False))


def test_the_test_profile_never_counts_ai_as_configured() -> None:
    config = settings(Environment.TEST, ollama_text_model="llama3.2")
    assert not local_ai_configured(config)


# --- Detection ---------------------------------------------------------------------


@pytest.mark.parametrize("reason", list(NullReason))
def test_detection_is_unavailable_for_every_null_detector(reason: NullReason) -> None:
    assert detector_status(NullDetector(reason)) is DetectorStatus.UNAVAILABLE


def test_the_container_reports_the_detector_it_built(tmp_path: Path) -> None:
    model = tmp_path / "model.onnx"
    model.write_bytes(b"not a real model")
    config = settings(
        detector_enabled=True, detector_model_path=str(model), detector_model_sha256=SHA
    )
    container = ServiceContainer(config, ai_providers=AIProviders(local=None, cloud=None))
    assert container.diagnostics.report().detection is DetectorStatus.UNAVAILABLE  # checksum


def test_a_report_never_reads_the_model_file_again(tmp_path: Path) -> None:
    """Phase 13: each report rebuilt the detector, re-reading the 36 MB model (about 320 ms).

    Here the settings point to a file that does not exist, while the app runs a working
    detector: a report built from the settings would say unavailable.
    """
    config = settings(
        detector_enabled=True,
        detector_model_path=str(tmp_path / "gone-since-startup.onnx"),
        detector_model_sha256=SHA,
    )
    container = ServiceContainer(
        config, ai_providers=AIProviders(local=None, cloud=None), detector=_RealDetector()
    )
    for _ in range(3):
        assert container.diagnostics.report().detection is DetectorStatus.AVAILABLE


class _RealDetector(ObjectDetector):
    def detect(self, image: Image.Image) -> DetectionResult:  # noqa: ARG002 (interface)
        raise AssertionError("diagnostics must never run the detector")


def test_a_real_detector_is_reported_available_without_being_run() -> None:
    assert detector_status(_RealDetector()) is DetectorStatus.AVAILABLE


# --- Firestore ---------------------------------------------------------------------


def test_firestore_reachable() -> None:
    assert service().firestore_status() is FirestoreStatus.REACHABLE


def test_firestore_failure_is_only_a_status(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="findback.diagnostics"):
        assert service(ping=down).firestore_status() is FirestoreStatus.UNREACHABLE
    assert "RuntimeError" in caplog.text
    assert DETAIL not in caplog.text
    assert "127.0.0.1" not in caplog.text
    assert "demo-findback" not in caplog.text


# --- The report --------------------------------------------------------------------


def test_report_with_nothing_switched_on() -> None:
    report = service().report()
    assert report.model_dump(mode="json") == {
        "backend": "ok",
        "firestore": "reachable",
        "localAi": "off",
        "cloudAi": "off",
        "detection": "unavailable",
    }


def test_report_with_providers_built_and_firestore_down() -> None:
    report = service(local=True, cloud=True, ping=down).report()
    assert report.firestore is FirestoreStatus.UNREACHABLE
    assert report.local_ai is ProviderStatus.AVAILABLE
    assert report.cloud_ai is ProviderStatus.AVAILABLE


def test_report_never_carries_a_secret_or_configuration_value() -> None:
    config = settings(gemini_api_key=KEY, ollama_text_model="llama3.2")
    report = service(config, ping=down).report()
    assert report.cloud_ai is ProviderStatus.UNAVAILABLE  # configured, not built
    assert report.local_ai is ProviderStatus.UNAVAILABLE
    text = report.model_dump_json()
    for value in (KEY, "llama3.2", PROJECT_BY_ENV[Environment.DEV], "127.0.0.1", DETAIL, "dev"):
        assert value not in text


# --- Local AI readiness ---------------------------------------------------------------


class _Ready:
    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.calls = 0

    def __call__(self) -> bool:
        self.calls += 1
        return self.answer


def _local(ready: _Ready | None, *, built: bool = True) -> DiagnosticsService:
    config = settings(ollama_text_model="qwen2.5:1.5b")
    return DiagnosticsService(
        config,
        local_ai_built=built,
        cloud_ai_built=False,
        ping=ok,
        detector=NullDetector(NullReason.DISABLED),
        local_ai_ready=ready,
    )


def test_a_local_model_is_available_only_when_its_server_has_it() -> None:
    assert _local(_Ready(True)).report().local_ai is ProviderStatus.AVAILABLE
    assert _local(_Ready(False)).report().local_ai is ProviderStatus.UNAVAILABLE


def test_readiness_is_not_asked_when_nothing_was_built() -> None:
    ready = _Ready(True)
    assert _local(ready, built=False).report().local_ai is ProviderStatus.UNAVAILABLE
    assert ready.calls == 0


def test_a_provider_without_a_readiness_check_counts_as_built() -> None:
    assert _local(None).report().local_ai is ProviderStatus.AVAILABLE
