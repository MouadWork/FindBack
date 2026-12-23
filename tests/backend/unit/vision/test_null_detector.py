"""NullDetector, detector settings and the detector factory (architecture section 8.6)."""

from pathlib import Path
from typing import Any, NoReturn

import pytest
from PIL import Image
from pydantic import ValidationError

from findback_backend.settings import TEST_PROJECT_ID, Settings
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.factory import build_detector
from findback_backend.vision.null import NullDetector, NullReason
from findback_contracts.detections import UNAVAILABLE
from findback_contracts.enums import DetectionStatus

SHA = "ab" * 32
BASE: dict[str, Any] = {
    "env": "test",
    "firebase_project_id": TEST_PROJECT_ID,
    "firestore_emulator_host": "127.0.0.1:8080",
    "firebase_auth_emulator_host": "127.0.0.1:9099",
}


def settings(**values: Any) -> Settings:
    """Explicit values only (no environment or .env)."""
    return Settings.model_validate(BASE | values)


def image() -> Image.Image:
    return Image.new("RGB", (64, 48), "white")


# --- NullDetector ------------------------------------------------------------------


@pytest.mark.parametrize("reason", list(NullReason))
def test_null_detector_reports_unavailable_and_nothing_else(reason: NullReason) -> None:
    detector = NullDetector(reason)
    result = detector.detect(image())
    assert isinstance(detector, ObjectDetector)
    assert detector.reason is reason
    assert result is UNAVAILABLE
    assert result.status is DetectionStatus.UNAVAILABLE
    assert result.objects == []
    assert result.suggested_category is None


class _Untouchable(Image.Image):
    def __getattribute__(self, name: str) -> Any:
        raise AssertionError(f"NullDetector read the image ({name})")


def test_null_detector_never_looks_at_the_image() -> None:
    untouchable = object.__new__(_Untouchable)  # any attribute access fails
    assert NullDetector(NullReason.DISABLED).detect(untouchable) is UNAVAILABLE


def test_the_interface_cannot_be_used_directly() -> None:
    with pytest.raises(TypeError):
        ObjectDetector()  # type: ignore[abstract]


# --- Settings ----------------------------------------------------------------------


@pytest.mark.usefixtures("emulator_env")
def test_detection_is_off_by_default() -> None:
    configured = settings()
    assert configured.detector_enabled is False
    assert configured.detector_model_path is None
    assert configured.detector_model_sha256 is None
    assert configured.detector_min_confidence == 0.3
    assert configured.detector_max_detections == 25
    assert configured.detector_input_size == 416
    assert configured.detector_tiles == 2


@pytest.mark.usefixtures("emulator_env")
def test_blank_values_from_env_files_mean_unset() -> None:
    configured = settings(detector_model_path="", detector_model_sha256="  ")
    assert configured.detector_model_path is None
    assert configured.detector_model_sha256 is None


@pytest.mark.usefixtures("emulator_env")
def test_the_checksum_is_normalized() -> None:
    assert settings(detector_model_sha256=f" {SHA.upper()} ").detector_model_sha256 == SHA


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("checksum", ["ab" * 31, "ab" * 33, "g" * 64, "0123456789ab"])
def test_a_malformed_checksum_is_refused(checksum: str) -> None:
    with pytest.raises(ValidationError, match="64 hexadecimal digits"):
        settings(detector_model_sha256=checksum)


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize(
    "missing", [{}, {"detector_model_path": "model.onnx"}, {"detector_model_sha256": SHA}]
)
def test_enabling_detection_requires_a_pinned_model(missing: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="never used unverified"):
        settings(detector_enabled=True, **missing)


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize(
    "values",
    [
        {"detector_min_confidence": 0.0},
        {"detector_min_confidence": 1.01},
        {"detector_min_confidence": float("nan")},
        {"detector_max_detections": 0},
        {"detector_max_detections": 26},
        {"detector_tiles": 0},
        {"detector_tiles": 4},
        {"detector_input_size": 0},
        {"detector_input_size": 288},
        {"detector_input_size": 600},
        {"detector_input_size": 1312},
    ],
)
def test_threshold_and_maximum_limits(values: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        settings(**values)


@pytest.mark.usefixtures("emulator_env")
def test_threshold_and_maximum_can_be_tightened() -> None:
    configured = settings(detector_min_confidence=0.6, detector_max_detections=3)
    assert (configured.detector_min_confidence, configured.detector_max_detections) == (0.6, 3)


def test_settings_read_detector_variables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, emulator_env: dict[str, str]
) -> None:
    assert emulator_env
    monkeypatch.chdir(tmp_path)  # no .env file here
    monkeypatch.setenv("FINDBACK_ENV", "test")
    monkeypatch.setenv("FINDBACK_FIREBASE_PROJECT_ID", TEST_PROJECT_ID)
    monkeypatch.setenv("FINDBACK_DETECTOR_ENABLED", "true")
    monkeypatch.setenv("FINDBACK_DETECTOR_MODEL_PATH", str(tmp_path / "model.onnx"))
    monkeypatch.setenv("FINDBACK_DETECTOR_MODEL_SHA256", SHA)
    monkeypatch.setenv("FINDBACK_DETECTOR_MIN_CONFIDENCE", "0.5")
    monkeypatch.setenv("FINDBACK_DETECTOR_MAX_DETECTIONS", "5")
    monkeypatch.setenv("FINDBACK_DETECTOR_INPUT_SIZE", "640")
    configured = Settings()
    assert configured.detector_enabled is True
    assert configured.detector_model_path == tmp_path / "model.onnx"
    assert configured.detector_model_sha256 == SHA
    assert (configured.detector_min_confidence, configured.detector_max_detections) == (0.5, 5)
    assert configured.detector_input_size == 640


# --- Factory -----------------------------------------------------------------------


def _reason(detector: ObjectDetector) -> NullReason:
    assert isinstance(detector, NullDetector)
    return detector.reason


@pytest.mark.usefixtures("emulator_env")
def test_disabled_detection_uses_the_null_detector(tmp_path: Path) -> None:
    model = tmp_path / "model.onnx"
    model.write_bytes(b"not a model")
    configured = settings(detector_model_path=str(model), detector_model_sha256=SHA)
    assert _reason(build_detector(configured)) is NullReason.DISABLED
    assert build_detector(settings()).detect(image()) is UNAVAILABLE


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize("name", ["absent.onnx", "folder"])
def test_a_missing_model_uses_the_null_detector(tmp_path: Path, name: str) -> None:
    (tmp_path / "folder").mkdir()
    configured = settings(
        detector_enabled=True, detector_model_path=str(tmp_path / name), detector_model_sha256=SHA
    )
    detector = build_detector(configured)
    assert _reason(detector) is NullReason.MODEL_MISSING
    assert detector.detect(image()) is UNAVAILABLE


@pytest.mark.usefixtures("emulator_env")
def test_a_model_whose_checksum_does_not_match_is_never_loaded(tmp_path: Path) -> None:
    """V2: the file is hashed first; a mismatch never reaches the loader."""
    model = tmp_path / "model.onnx"
    model.write_bytes(b"not a model")
    configured = settings(
        detector_enabled=True, detector_model_path=str(model), detector_model_sha256=SHA
    )

    def never(_data: bytes) -> NoReturn:
        raise AssertionError("an unverified model was loaded")

    detector = build_detector(configured, loader=never)
    assert _reason(detector) is NullReason.CHECKSUM_MISMATCH
    assert detector.detect(image()) is UNAVAILABLE
    assert model.read_bytes() == b"not a model"


@pytest.mark.usefixtures("emulator_env")
def test_a_settings_object_without_a_path_is_treated_as_missing() -> None:
    """Defence in depth: validation forbids this, but the factory still refuses to guess."""
    configured = settings().model_copy(update={"detector_enabled": True})
    assert _reason(build_detector(configured)) is NullReason.MODEL_MISSING
