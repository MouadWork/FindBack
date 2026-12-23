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

**Tiles** (``tiles`` of 2 or more): a small object in a large photo covers only a few cells of
one pass, so the same network also looks at ``tiles x tiles`` overlapping parts of the photo.
A box cut by an inner tile border is dropped (the neighbouring tile or the whole-photo pass
sees it complete), tile scores must be a little higher, and one suppression runs over all
boxes in photo coordinates. The settings were chosen by measurement, not by eye
(``docs/detector_evaluation.md``).

Any failure (unexpected output shape, non-finite numbers, OpenCV error) gives an
``unavailable`` result, never an exception and never a partial guess. So does a model
whose box centres are not grid offsets: a candidate centre more than
``_MAX_CENTRE_OFFSET`` cells from its own cell means the export already decoded the boxes
(pixel coordinates), and decoding them again would place every box wrongly.
"""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from typing import Final, NamedTuple, Protocol, final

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
TILE_OVERLAP: Final = 0.2  # of a tile's side, shared with its neighbour
TILE_CONFIDENCE_MARGIN: Final = 0.15  # added to the threshold: a tile shows less context
_CUT_MARGIN: Final = 2.0  # pixels: a box this close to an inner tile border was cut by it
# Tiled runs only. Part of an object seen again inside the whole one, and one object
# reported under two labels.
_SAME_LABEL_INSIDE: Final = 0.8
_OTHER_LABEL_IOU: Final = 0.8
# Raw size outputs are clipped before exp(): a broken model must not overflow.
_MAX_LOG_SIZE: Final = 10.0
_BOX_FIELDS: Final = 5  # cx, cy, w, h, objectness
# Raw YOLOX centre offsets sit near [0, 1) cells; pixel coordinates are far larger.
_MAX_CENTRE_OFFSET: Final = 8.0

FloatArray = npt.NDArray[np.float32]


class _Found(NamedTuple):
    """Candidate boxes of one pass: corners in photo pixels, classes and scores."""

    corners: npt.NDArray[np.float64]
    classes: npt.NDArray[np.int64]
    scores: npt.NDArray[np.float64]


class _Tile(NamedTuple):
    """A part of the photo, in photo pixels."""

    left: int
    top: int
    width: int
    height: int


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


def tile_layout(width: int, height: int, count: int) -> list[_Tile]:
    """``count x count`` equal tiles that overlap by ``TILE_OVERLAP`` and cover the photo."""
    span = count - (count - 1) * TILE_OVERLAP
    tile_w, tile_h = max(1, int(width / span)), max(1, int(height / span))
    steps = range(count)
    return [
        _Tile(
            round(column * (width - tile_w) / (count - 1)),
            round(row * (height - tile_h) / (count - 1)),
            tile_w,
            tile_h,
        )
        for row in steps
        for column in steps
    ]


def _uncut(found: _Found, tile: _Tile, width: int, height: int) -> _Found:
    """``found`` (in tile pixels) without boxes cut by a tile border inside the photo."""
    x1, y1, x2, y2 = found.corners.T
    keep = np.ones(len(found.scores), dtype=bool)
    if tile.left > 0:
        keep &= x1 >= _CUT_MARGIN
    if tile.top > 0:
        keep &= y1 >= _CUT_MARGIN
    if tile.left + tile.width < width:
        keep &= x2 <= tile.width - _CUT_MARGIN
    if tile.top + tile.height < height:
        keep &= y2 <= tile.height - _CUT_MARGIN
    offset = np.array([tile.left, tile.top, tile.left, tile.top], dtype=np.float64)
    return _Found(found.corners[keep] + offset, found.classes[keep], found.scores[keep])


def _without_repeats(found: _Found, order: Sequence[int]) -> list[int]:
    """``order`` (best first) without the repeats that per-label suppression leaves behind."""
    kept: list[int] = []
    for index in order:
        x1, y1, x2, y2 = found.corners[index]
        area = (x2 - x1) * (y2 - y1)
        repeat = False
        for other in kept:
            ox1, oy1, ox2, oy2 = found.corners[other]
            shared = max(0.0, min(x2, ox2) - max(x1, ox1)) * max(0.0, min(y2, oy2) - max(y1, oy1))
            if shared <= 0:
                continue
            other_area = (ox2 - ox1) * (oy2 - oy1)
            if found.classes[index] == found.classes[other]:
                repeat = shared / min(area, other_area) > _SAME_LABEL_INSIDE
            else:
                repeat = shared / (area + other_area - shared) > _OTHER_LABEL_IOU
            if repeat:
                break
        if not repeat:
            kept.append(index)
    return kept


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
        tiles: int = 1,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        if input_size <= 0 or input_size % max(STRIDES):
            raise ValueError("input size must be a positive multiple of 32")
        if tiles < 1:
            raise ValueError("tiles must be at least 1")
        self._net = net
        self._lock = threading.Lock()  # one cv2.dnn.Net must not run two passes at once
        self.model_name = model_name
        self._checksum = model_sha256[:DETECTION_CHECKSUM_LENGTH]
        self._min_confidence = min_confidence
        self._max_detections = min(max_detections, DETECTIONS_MAX)
        self._size = input_size
        self._tiles = tiles
        self._clock = clock
        self._cells, self._strides = _grid(input_size)

    def detect(self, image: Image.Image) -> DetectionResult:
        return self.inspect(image).result

    def inspect(self, image: Image.Image) -> Inspection:
        started = self._clock()
        try:
            found = self._look(image)
            objects, people = self._report(found, image.width, image.height)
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

    def _look(self, image: Image.Image) -> _Found:
        """Every candidate box: the whole photo, then its tiles."""
        passes = [self._candidates(*self._run(image), self._min_confidence)]
        if self._tiles > 1:
            stricter = min(1.0, self._min_confidence + TILE_CONFIDENCE_MARGIN)
            for tile in tile_layout(image.width, image.height, self._tiles):
                part = image.crop(
                    (tile.left, tile.top, tile.left + tile.width, tile.top + tile.height)
                )
                found = self._candidates(*self._run(part), stricter)
                passes.append(_uncut(found, tile, image.width, image.height))
        return _Found(
            np.concatenate([found.corners for found in passes]),
            np.concatenate([found.classes for found in passes]),
            np.concatenate([found.scores for found in passes]),
        )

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

    def _candidates(self, rows: FloatArray, scale: float, threshold: float) -> _Found:
        class_scores = rows[:, _BOX_FIELDS:] * rows[:, 4:5]
        classes = class_scores.argmax(axis=1)
        scores = class_scores[np.arange(len(rows)), classes]
        keep = scores >= threshold
        rows, classes, scores = rows[keep], classes[keep], scores[keep]
        if len(rows) and float(np.abs(rows[:, 0:2]).max()) > _MAX_CENTRE_OFFSET:
            raise ValueError("box centres are not grid offsets")
        strides = self._strides[keep]
        centres = (rows[:, 0:2] + self._cells[keep]) * strides
        sizes = np.exp(np.clip(rows[:, 2:4], -_MAX_LOG_SIZE, _MAX_LOG_SIZE)) * strides
        # Corners in the pixels of the picture given (the letterbox is top-left aligned).
        corners = np.concatenate((centres - sizes / 2, centres + sizes / 2), axis=1) / scale
        return _Found(
            corners.astype(np.float64), classes.astype(np.int64), scores.astype(np.float64)
        )

    def _report(
        self, found: _Found, width: int, height: int
    ) -> tuple[list[DetectedObject], list[DetectionBox]]:
        """Suppress repeats, split people off and number the objects, best first."""
        corners, classes, scores = found
        if not len(scores):
            return [], []
        xywh = np.concatenate((corners[:, :2], corners[:, 2:] - corners[:, :2]), axis=1)
        kept = cv2.dnn.NMSBoxesBatched(
            xywh.tolist(), scores.tolist(), classes.tolist(), self._min_confidence, NMS_IOU
        )
        order = sorted((int(i) for i in np.asarray(kept).reshape(-1)), key=lambda i: -scores[i])
        if self._tiles > 1:
            order = _without_repeats(found, order)
        objects: list[DetectedObject] = []
        people: list[DetectionBox] = []
        for index in order:
            box = _normalised(corners[index], width, height)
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
                    id=f"d{len(objects) + 1}",
                    label=label,
                    category_hint=category_hint(label),
                    confidence=float(scores[index]),
                    box=box,
                )
            )
        return objects, people
