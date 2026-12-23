"""Choose the detector from the settings (architecture section 8.6).

A model is loaded only after its SHA-256 matches the pinned value, and only from the
bytes that were hashed (the file is read once, so it cannot change in between). Nothing
is ever downloaded: a missing, unreadable, oversized, mismatching or unloadable model
just means detection is unavailable (``NullDetector``).
"""

import hashlib
import hmac
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Final

import cv2
import numpy as np

from findback_backend.settings import Settings
from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.null import NullDetector, NullReason
from findback_backend.vision.onnx_yolox import YOLOX_TINY_INPUT, Net, OnnxYoloDetector
from findback_contracts.limits import DETECTION_MODEL_NAME_MAX

logger = logging.getLogger(__name__)

# YOLOX-Tiny is about 20 MB and YOLOX-S about 36 MB; a far larger file is not a model
# that was approved.
MODEL_MAX_BYTES: Final = 256 * 1024 * 1024

NetLoader = Callable[[bytes], Net]


def load_onnx(data: bytes) -> Net:
    """Load an ONNX network into OpenCV DNN from bytes already in memory."""
    net: Net = cv2.dnn.readNetFromONNX(np.frombuffer(data, dtype=np.uint8))
    return net


def _read_capped(path: Path) -> bytes | None:
    with path.open("rb") as handle:
        data = handle.read(MODEL_MAX_BYTES + 1)
    return None if len(data) > MODEL_MAX_BYTES else data


def build_detector(settings: Settings, *, loader: NetLoader = load_onnx) -> ObjectDetector:
    if not settings.detector_enabled:
        return NullDetector(NullReason.DISABLED)
    return detector_from_file(
        settings.detector_model_path,
        settings.detector_model_sha256,
        min_confidence=settings.detector_min_confidence,
        max_detections=settings.detector_max_detections,
        input_size=settings.detector_input_size,
        tiles=settings.detector_tiles,
        loader=loader,
    )


def detector_from_file(
    model: Path | None,
    pinned: str | None,
    *,
    min_confidence: float,
    max_detections: int,
    input_size: int = YOLOX_TINY_INPUT,
    tiles: int = 1,
    loader: NetLoader = load_onnx,
) -> ObjectDetector:
    """The detector for one model file, verified against its pinned SHA-256 first."""
    if model is None or pinned is None or not model.is_file():
        return NullDetector(NullReason.MODEL_MISSING)
    try:
        data = _read_capped(model)
    except OSError:
        return NullDetector(NullReason.MODEL_UNREADABLE)
    if data is None:
        return NullDetector(NullReason.MODEL_UNREADABLE)
    digest = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(digest, pinned):
        logger.warning("detector model checksum does not match the pinned value")
        return NullDetector(NullReason.CHECKSUM_MISMATCH)
    try:
        net = loader(data)
    except (cv2.error, ValueError, MemoryError) as error:
        logger.warning("detector model could not be loaded (%s)", type(error).__name__)
        return NullDetector(NullReason.LOAD_FAILED)
    return OnnxYoloDetector(
        net,
        model_name=model.stem[:DETECTION_MODEL_NAME_MAX],
        model_sha256=digest,
        min_confidence=min_confidence,
        max_detections=max_detections,
        input_size=input_size,
        tiles=tiles,
    )
