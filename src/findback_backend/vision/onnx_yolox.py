"""YOLOX object detection with OpenCV DNN on the local CPU (architecture section 8.6, V2).

The detector receives an already-loaded network (the factory loads it only after the
model file's SHA-256 matched the pinned value). It never reads files and never touches
the network. Tests hand it a fake network that returns synthetic outputs, so no model is
needed to test the decoding.

Pipeline (the YOLOX reference pre- and post-processing):

1. **Letterbox:** scale the image to fit a square input, top-left aligned, and pad the
   rest with grey (114). Channels are BGR, pixel values 0-255, no normalisation.
2. **Inference:** one forward pass; the raw output has one row per grid cell over the
   strides 8, 16 and 32: ``[cx, cy, w, h, objectness, 80 class scores]``. Objectness and
   class scores are already sigmoid outputs; the box values are grid offsets.
3. **Decoding:** centre = (offset + cell) x stride, size = exp(raw) x stride; the score is
   objectness x best class score.
4. **Filtering:** drop scores below the threshold, then class-aware non-maximum
   suppression. Person boxes are split off: they are never reported as objects.

Any failure (unexpected output shape, non-finite numbers, OpenCV error) gives an
``unavailable`` result, never an exception and never a partial guess. So does a model
whose box centres are not grid offsets: a candidate centre more than
``_MAX_CENTRE_OFFSET`` cells from its own cell means the export already decoded the boxes
(pixel coordinates), and decoding them again would place every box wrongly.
"""

import logging
import threading
import time
from collections.abc import Callable
from typing import Final, Protocol, final

import cv2
import numpy as np
import numpy.typing as npt
from PIL import Image

from findback_backend.vision.base import Inspection, ObjectDetector
from findback_backend.vision.labels import (
    COCO_LABELS,
    NEVER_REPORTED,
    category_hint,
    label_for_class,
    suggest_category,
)
from findback_contracts.detections import (
    PERSON_LABEL,
    UNAVAILABLE,
    DetectedObject,
    DetectionBox,
    DetectionResult,
)
from findback_contracts.enums import DetectionStatus
from findback_contracts.limits import DETECTION_CHECKSUM_LENGTH, DETECTIONS_MAX

logger = logging.getLogger(__name__)

YOLOX_TINY_INPUT: Final = 416
STRIDES: Final = (8, 16, 32)
PAD_VALUE: Final = 114
NMS_IOU: Final = 0.45
# Raw size outputs are clipped before exp(): a broken model must not overflow.
_MAX_LOG_SIZE: Final = 10.0
_BOX_FIELDS: Final = 5  # cx, cy, w, h, objectness
# Raw YOLOX centre offsets sit near [0, 1) cells; pixel coordinates are far larger.
_MAX_CENTRE_OFFSET: Final = 8.0

FloatArray = npt.NDArray[np.float32]


class Net(Protocol):
    """The two ``cv2.dnn.Net`` methods the detector uses."""

    def setInput(self, blob: FloatArray) -> None: ...  # noqa: N802 (OpenCV name)

    def forward(self) -> npt.ArrayLike: ...


def _grid(size: int) -> tuple[FloatArray, FloatArray]:
    """Cell coordinates and the stride of every output row, in YOLOX order."""
    cells: list[FloatArray] = []
    strides: list[FloatArray] = []
    for stride in STRIDES:
        side = size // stride
        xs, ys = np.meshgrid(np.arange(side), np.arange(side))
        cell = np.stack((xs, ys), axis=2).reshape(-1, 2).astype(np.float32)
        cells.append(cell)
        strides.append(np.full((cell.shape[0], 1), stride, dtype=np.float32))
    return np.concatenate(cells), np.concatenate(strides)


def letterbox(image: Image.Image, size: int) -> tuple[FloatArray, float]:
    """The network input (1 x 3 x size x size, BGR) and the scale applied to the image."""
    rgb = np.asarray(image.convert("RGB"))
    height, width = rgb.shape[:2]
    scale = min(size / height, size / width)
    new_w, new_h = max(1, int(width * scale)), max(1, int(height * scale))
    resized = cv2.resize(rgb[:, :, ::-1], (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    padded = np.full((size, size, 3), PAD_VALUE, dtype=np.uint8)
    padded[:new_h, :new_w] = resized
    blob = np.ascontiguousarray(padded.transpose(2, 0, 1)[np.newaxis], dtype=np.float32)
    return blob, scale


def _normalised(corners: npt.NDArray[np.float64], width: int, height: int) -> DetectionBox | None:
    """A box as fractions of the image, or ``None`` if nothing of it is inside."""
    x1, y1, x2, y2 = (float(v) for v in corners)
    x1, x2 = min(max(x1, 0.0), width), min(max(x2, 0.0), width)
    y1, y2 = min(max(y1, 0.0), height), min(max(y2, 0.0), height)
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return None
    return DetectionBox(
        x=x1 / width, y=y1 / height, width=(x2 - x1) / width, height=(y2 - y1) / height
    )


@final
class OnnxYoloDetector(ObjectDetector):
    """YOLOX on OpenCV DNN. Holds a verified network; safe to share between threads."""

    def __init__(
        self,
        net: Net,
        *,
        model_name: str,
        model_sha256: str,
        min_confidence: float,
        max_detections: int = DETECTIONS_MAX,
        input_size: int = YOLOX_TINY_INPUT,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        if input_size <= 0 or input_size % max(STRIDES):
            raise ValueError("input size must be a positive multiple of 32")
        self._net = net
        self._lock = threading.Lock()  # one cv2.dnn.Net must not run two passes at once
        self.model_name = model_name
        self._checksum = model_sha256[:DETECTION_CHECKSUM_LENGTH]
        self._min_confidence = min_confidence
        self._max_detections = min(max_detections, DETECTIONS_MAX)
        self._size = input_size
        self._clock = clock
        self._cells, self._strides = _grid(input_size)

    def detect(self, image: Image.Image) -> DetectionResult:
        return self.inspect(image).result

    def inspect(self, image: Image.Image) -> Inspection:
        started = self._clock()
        try:
            raw = self._run(image)
            objects, people = self._decode(raw, image.width, image.height)
        except (cv2.error, ValueError, TypeError, MemoryError) as error:
            # A fixed message: never the image, the path or OpenCV's text.
            logger.warning("object detection failed (%s)", type(error).__name__)
            return Inspection(UNAVAILABLE)
        latency = max(0, round((self._clock() - started) * 1000))
        result = DetectionResult(
            status=DetectionStatus.OK,
            model=self.model_name,
            model_sha256=self._checksum,
            latency_ms=latency,
            objects=objects,
            suggested_category=suggest_category(objects),
        )
        return Inspection(result, tuple(people))

    def _run(self, image: Image.Image) -> tuple[FloatArray, float]:
        blob, scale = letterbox(image, self._size)
        with self._lock:
            self._net.setInput(blob)
            output = np.asarray(self._net.forward(), dtype=np.float32)
        expected = (1, self._cells.shape[0], _BOX_FIELDS + len(COCO_LABELS))
        if output.shape != expected:
            raise ValueError(f"unexpected output shape {output.shape}")
        if not np.isfinite(output).all():
            raise ValueError("non-finite model output")
        return output[0], scale

    def _decode(
        self, raw: tuple[FloatArray, float], width: int, height: int
    ) -> tuple[list[DetectedObject], list[DetectionBox]]:
        rows, scale = raw
        class_scores = rows[:, _BOX_FIELDS:] * rows[:, 4:5]
        classes = class_scores.argmax(axis=1)
        scores = class_scores[np.arange(len(rows)), classes]
        keep = scores >= self._min_confidence
        if not keep.any():
            return [], []
        rows, classes, scores = rows[keep], classes[keep], scores[keep]
        if float(np.abs(rows[:, 0:2]).max()) > _MAX_CENTRE_OFFSET:
            raise ValueError("box centres are not grid offsets")
        strides = self._strides[keep]
        centres = (rows[:, 0:2] + self._cells[keep]) * strides
        sizes = np.exp(np.clip(rows[:, 2:4], -_MAX_LOG_SIZE, _MAX_LOG_SIZE)) * strides
        # Corners in original-image pixels (the letterbox is top-left aligned).
        corners = np.concatenate((centres - sizes / 2, centres + sizes / 2), axis=1) / scale
        xywh = np.concatenate((corners[:, :2], corners[:, 2:] - corners[:, :2]), axis=1)
        kept = cv2.dnn.NMSBoxesBatched(
            xywh.astype(np.float64).tolist(),
            scores.astype(np.float64).tolist(),
            classes.astype(np.int64).tolist(),
            self._min_confidence,
            NMS_IOU,
        )
        order = sorted((int(i) for i in np.asarray(kept).reshape(-1)), key=lambda i: -scores[i])
        objects: list[DetectedObject] = []
        people: list[DetectionBox] = []
        for index in order:
            box = _normalised(corners[index].astype(np.float64), width, height)
            if box is None:
                continue
            label = label_for_class(int(classes[index]))
            if label == PERSON_LABEL:
                if len(people) < DETECTIONS_MAX:
                    people.append(box)
                continue
            if label in NEVER_REPORTED or len(objects) >= self._max_detections:
                continue
            objects.append(
                DetectedObject(
                    label=label,
                    category_hint=category_hint(label),
                    confidence=float(scores[index]),
                    box=box,
                )
            )
        return objects, people
