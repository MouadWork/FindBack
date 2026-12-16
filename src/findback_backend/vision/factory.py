"""Choose the detector from the settings (architecture section 8.6).

Milestone V1: every path ends in a ``NullDetector``. V2 adds the ONNX detector, which
will load a model only after its SHA-256 matches the pinned value. Nothing is ever
downloaded: a missing model file just means detection is unavailable.
"""

from findback_backend.settings import Settings
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.null import NullDetector, NullReason


def build_detector(settings: Settings) -> ObjectDetector:
    if not settings.detector_enabled:
        return NullDetector(NullReason.DISABLED)
    model = settings.detector_model_path
    if model is None or not model.is_file():
        return NullDetector(NullReason.MODEL_MISSING)
    return NullDetector(NullReason.RUNTIME_NOT_BUILT)
