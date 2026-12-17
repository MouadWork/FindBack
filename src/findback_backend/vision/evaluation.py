"""Measuring a detector on labelled photos (architecture section 8.6, milestone V6).

Nothing here knows any result in advance: every number in a report is computed from a
detector actually run on the photos of a manifest. A detector that reports
``unavailable`` for any photo stops the evaluation with ``EvaluationError``, so a report
never mixes measured and missing results and never stands in for a model that did not run.

Metrics (all at one IoU threshold, 0.5 by default, like PASCAL VOC):
- per label: ground-truth boxes, predictions, true positives and average precision (AP,
  all-point interpolation of the precision-recall curve);
- mAP: the mean AP over labels that have at least one ground-truth box;
- overall precision and recall of the detections the detector reports at its own
  confidence threshold;
- category suggestion accuracy over photos whose manifest names an expected category;
- latency: median and 95th percentile (nearest rank) of the detector's own timings.

The manifest is JSON written by a person who labelled the photos::

    {"version": 1, "images": [
        {"file": "bag-01.jpg", "category": "bags",
         "objects": [{"label": "backpack",
                      "box": {"x": 0.1, "y": 0.2, "width": 0.4, "height": 0.5}}]}
    ]}

Boxes are fractions of the image, as in ``DetectionBox``. Labels are COCO labels the
detector can report; ``person`` is refused, because people are never reported as objects.
"""

import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Final

from PIL import Image

from findback_backend.vision.base import ObjectDetector
from findback_backend.vision.labels import COCO_LABELS, NEVER_REPORTED
from findback_contracts.detections import DetectionBox
from findback_contracts.enums import DetectionStatus, ItemCategory

MANIFEST_VERSION: Final = 1
DEFAULT_IOU: Final = 0.5
REPORTABLE_LABELS: Final = frozenset(COCO_LABELS) - NEVER_REPORTED


class EvaluationError(Exception):
    """The evaluation cannot give an honest result. The message is safe to print."""


@dataclass(frozen=True, slots=True)
class Truth:
    label: str
    box: DetectionBox


@dataclass(frozen=True, slots=True)
class Prediction:
    label: str
    confidence: float
    box: DetectionBox


@dataclass(frozen=True, slots=True)
class LabelledImage:
    """One photo of the manifest: where it is and what a person saw in it."""

    file: str
    truths: tuple[Truth, ...]
    category: ItemCategory | None = None


@dataclass(frozen=True, slots=True)
class Case:
    """One photo after the detector ran on it."""

    image: LabelledImage
    predictions: tuple[Prediction, ...]
    suggested: ItemCategory | None
    latency_ms: int


@dataclass(frozen=True, slots=True)
class LabelScore:
    truths: int
    predictions: int
    true_positives: int
    average_precision: float | None  # None: no ground truth, so AP is undefined


@dataclass(frozen=True, slots=True)
class Report:
    iou_threshold: float
    images: int
    truths: int
    predictions: int
    true_positives: int
    precision: float | None
    recall: float | None
    mean_average_precision: float | None
    labels: Mapping[str, LabelScore]
    category_cases: int
    category_correct: int
    latency_ms_median: float | None
    latency_ms_p95: float | None
    notes: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        return {
            "iouThreshold": self.iou_threshold,
            "images": self.images,
            "truths": self.truths,
            "predictions": self.predictions,
            "truePositives": self.true_positives,
            "precision": self.precision,
            "recall": self.recall,
            "meanAveragePrecision": self.mean_average_precision,
            "labels": {
                label: {
                    "truths": score.truths,
                    "predictions": score.predictions,
                    "truePositives": score.true_positives,
                    "averagePrecision": score.average_precision,
                }
                for label, score in sorted(self.labels.items())
            },
            "categoryCases": self.category_cases,
            "categoryCorrect": self.category_correct,
            "categoryAccuracy": _ratio(self.category_correct, self.category_cases),
            "latencyMsMedian": self.latency_ms_median,
            "latencyMsP95": self.latency_ms_p95,
            "notes": list(self.notes),
        }


# --- geometry and metrics ----------------------------------------------------------------


def iou(a: DetectionBox, b: DetectionBox) -> float:
    """Intersection over union of two boxes (0 when they do not overlap)."""
    width = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
    height = min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    if width <= 0 or height <= 0:
        return 0.0
    overlap = width * height
    return overlap / (a.width * a.height + b.width * b.height - overlap)


def _ratio(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole


def average_precision(hits: Sequence[bool], truths: int) -> float | None:
    """All-point interpolated AP of predictions already sorted by falling confidence.

    ``hits[i]`` says whether the i-th prediction matched a ground-truth box.
    """
    if truths == 0:
        return None
    points: list[tuple[float, float]] = []  # (recall, precision) after each prediction
    found = 0
    for rank, hit in enumerate(hits, start=1):
        found += hit
        points.append((found / truths, found / rank))
    area, best, previous_recall = 0.0, 0.0, 0.0
    # Walk from the highest recall down, keeping the best precision seen so far.
    envelope: list[tuple[float, float]] = []
    for recall, precision in reversed(points):
        best = max(best, precision)
        envelope.append((recall, best))
    for recall, precision in reversed(envelope):
        area += (recall - previous_recall) * precision
        previous_recall = recall
    return area


def _percentile(values: Sequence[int], share: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(share * len(ordered)))
    return float(ordered[rank - 1])


def _median(values: Sequence[int]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2


def score(cases: Sequence[Case], iou_threshold: float = DEFAULT_IOU) -> Report:
    """The report for detector outputs already collected on labelled photos."""
    if not 0 < iou_threshold <= 1:
        raise EvaluationError("the IoU threshold must be above 0 and at most 1")
    labels = {t.label for c in cases for t in c.image.truths}
    labels |= {p.label for c in cases for p in c.predictions}
    scores: dict[str, LabelScore] = {}
    for label in labels:
        ranked = sorted(
            (
                (prediction.confidence, index, order, prediction.box)
                for index, case in enumerate(cases)
                for order, prediction in enumerate(case.predictions)
                if prediction.label == label
            ),
            key=lambda entry: (-entry[0], entry[1], entry[2]),
        )
        truths = {
            index: [t.box for t in case.image.truths if t.label == label]
            for index, case in enumerate(cases)
        }
        used: set[tuple[int, int]] = set()
        hits: list[bool] = []
        for _, index, _, box in ranked:
            best, best_at = iou_threshold, -1
            for at, truth in enumerate(truths[index]):
                overlap = iou(box, truth)
                if (index, at) not in used and overlap >= best:
                    best, best_at = overlap, at
            if best_at >= 0:
                used.add((index, best_at))
            hits.append(best_at >= 0)
        total = sum(len(boxes) for boxes in truths.values())
        scores[label] = LabelScore(total, len(hits), sum(hits), average_precision(hits, total))
    defined = [s.average_precision for s in scores.values() if s.average_precision is not None]
    all_truths = sum(s.truths for s in scores.values())
    all_predictions = sum(s.predictions for s in scores.values())
    true_positives = sum(s.true_positives for s in scores.values())
    expected = [c for c in cases if c.image.category is not None]
    latencies = [c.latency_ms for c in cases]
    return Report(
        iou_threshold=iou_threshold,
        images=len(cases),
        truths=all_truths,
        predictions=all_predictions,
        true_positives=true_positives,
        precision=_ratio(true_positives, all_predictions),
        recall=_ratio(true_positives, all_truths),
        mean_average_precision=sum(defined) / len(defined) if defined else None,
        labels=scores,
        category_cases=len(expected),
        category_correct=sum(c.suggested == c.image.category for c in expected),
        latency_ms_median=_median(latencies),
        latency_ms_p95=_percentile(latencies, 0.95),
        notes=_notes(len(cases), all_truths),
    )


def _notes(images: int, truths: int) -> tuple[str, ...]:
    notes = [
        "Confidences are the detector's own scores, not calibrated probabilities.",
        "Precision and recall count only detections above the detector's threshold.",
    ]
    if images < 100 or truths < 100:
        notes.append(
            f"Small sample ({images} photos, {truths} labelled objects): treat every "
            "number as indicative only."
        )
    return tuple(notes)


# --- manifest ----------------------------------------------------------------------------


def _safe_file(name: object) -> str:
    if not isinstance(name, str) or not name:
        raise EvaluationError("every image needs a file name")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise EvaluationError(f"image paths must stay inside the photo folder: {name!r}")
    return name


def _truth(entry: object, file: str) -> Truth:
    if not isinstance(entry, dict):
        raise EvaluationError(f"{file}: every object must be a JSON object")
    label = entry.get("label")
    if label in NEVER_REPORTED:
        raise EvaluationError(f"{file}: people are never reported, so they cannot be scored")
    if label not in REPORTABLE_LABELS:
        raise EvaluationError(f"{file}: {label!r} is not a label the detector can report")
    try:
        box = DetectionBox.model_validate(entry.get("box"))
    except ValueError:  # pydantic's ValidationError is a ValueError
        raise EvaluationError(f"{file}: a box must be x, y, width, height within 0-1") from None
    return Truth(str(label), box)


def _image(entry: object) -> LabelledImage:
    if not isinstance(entry, dict):
        raise EvaluationError("every image must be a JSON object")
    file = _safe_file(entry.get("file"))
    objects = entry.get("objects", [])
    if not isinstance(objects, list):
        raise EvaluationError(f"{file}: objects must be a list")
    category = entry.get("category")
    try:
        expected = None if category is None else ItemCategory(category)
    except ValueError:
        raise EvaluationError(f"{file}: unknown category {category!r}") from None
    return LabelledImage(file, tuple(_truth(o, file) for o in objects), expected)


def parse_manifest(text: str) -> tuple[LabelledImage, ...]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise EvaluationError("the manifest is not valid JSON") from None
    if not isinstance(data, dict) or data.get("version") != MANIFEST_VERSION:
        raise EvaluationError(f'the manifest must say "version": {MANIFEST_VERSION}')
    images = data.get("images")
    if not isinstance(images, list) or not images:
        raise EvaluationError("the manifest lists no images")
    parsed = tuple(_image(entry) for entry in images)
    files = [image.file for image in parsed]
    if len(set(files)) != len(files):
        raise EvaluationError("an image is listed twice")
    return parsed


# --- running a detector ------------------------------------------------------------------


def run(
    detector: ObjectDetector,
    images: Sequence[LabelledImage],
    load: Callable[[str], Image.Image],
) -> list[Case]:
    """Run the detector on every photo. Stops at the first ``unavailable`` result."""
    cases: list[Case] = []
    for image in images:
        result = detector.detect(load(image.file))
        if result.status is not DetectionStatus.OK or result.latency_ms is None:
            raise EvaluationError(
                f"detection was unavailable for {image.file}: no result is reported"
            )
        predictions = tuple(Prediction(o.label, o.confidence, o.box) for o in result.objects)
        cases.append(Case(image, predictions, result.suggested_category, result.latency_ms))
    return cases


def folder_loader(
    folder: Path, decode: Callable[[bytes], Image.Image]
) -> Callable[[str], Image.Image]:
    """Read photos from ``folder`` with the production decoder, never outside the folder."""
    root = folder.resolve()

    def load(name: str) -> Image.Image:
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise EvaluationError(f"photo not found in the folder: {name}")
        return decode(path.read_bytes())

    return load
