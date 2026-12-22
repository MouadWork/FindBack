"""The detector used whenever no verified model can run (architecture section 8.6)."""

from enum import StrEnum
from typing import final

from PIL import Image

from findback_backend.vision.base import ObjectDetector
from findback_contracts.detections import UNAVAILABLE, DetectionResult


class NullReason(StrEnum):
    """Why detection is unavailable. A fixed label, safe to log; never sent to clients."""

    DISABLED = "disabled"
    MODEL_MISSING = "model_missing"
    MODEL_UNREADABLE = "model_unreadable"  # could not be read, or far too large
    CHECKSUM_MISMATCH = "checksum_mismatch"  # never loaded: not the pinned file
    LOAD_FAILED = "load_failed"  # OpenCV DNN could not load it


@final
class NullDetector(ObjectDetector):
    """Reports ``unavailable`` with no objects. It never looks at the image."""

    def __init__(self, reason: NullReason) -> None:
        self.reason = reason

    def detect(self, image: Image.Image) -> DetectionResult:  # noqa: ARG002 (interface)
        return UNAVAILABLE
