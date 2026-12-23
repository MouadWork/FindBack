"""Keep only the object a user chose (architecture section 8.6).

A photo often shows more than the item: a bed, a laptop, a room. A post is about one object,
so every other detection is dropped before anything is stored, shown or compared. The choice
only selects among the server's own detections; it never adds one.
"""

from typing import Final

from findback_backend.vision.labels import COCO_CATEGORIES, NEVER_REPORTED
from findback_contracts.detections import DetectionBox, DetectionResult
from findback_contracts.enums import DetectionStatus

SAME_OBJECT_IOU: Final = 0.5


def is_object_label(label: str) -> bool:
    """Whether the detector can report ``label`` as an object (never ``person``)."""
    return label in COCO_CATEGORIES and label not in NEVER_REPORTED


def iou(a: DetectionBox, b: DetectionBox) -> float:
    """Intersection over union of two boxes (0 when they do not overlap)."""
    width = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
    height = min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    if width <= 0 or height <= 0:
        return 0.0
    overlap = width * height
    return overlap / (a.width * a.height + b.width * b.height - overlap)


def only_chosen(
    result: DetectionResult, label: str | None, box: DetectionBox
) -> DetectionResult | None:
    """``result`` with just the chosen object, or ``None`` if it was not detected there.

    A hand-drawn box has no label and matches nothing: the user drew it because the detector
    was wrong or silent about that object.
    """
    if result.status is not DetectionStatus.OK or label is None:
        return None
    same = [found for found in result.objects if found.label == label]
    best = max(same, key=lambda found: iou(found.box, box), default=None)
    if best is None or iou(best.box, box) < SAME_OBJECT_IOU:
        return None
    return result.model_copy(update={"objects": [best], "suggested_category": best.category_hint})
