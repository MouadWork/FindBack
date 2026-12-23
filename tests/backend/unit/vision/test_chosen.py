"""Only the object the user chose is kept (architecture section 8.6)."""

import pytest

from findback_backend.vision.chosen import is_object_label, only_chosen
from findback_contracts.detections import UNAVAILABLE, DetectedObject, DetectionBox, DetectionResult
from findback_contracts.enums import DetectionStatus, ItemCategory

BAG_BOX = DetectionBox(x=0.45, y=0.28, width=0.16, height=0.26)
FAR_BOX = DetectionBox(x=0.0, y=0.7, width=0.2, height=0.2)
BAG = DetectedObject(
    id="d2", label="backpack", category_hint=ItemCategory.BAGS, confidence=0.51, box=BAG_BOX
)
OTHER_BAG = BAG.model_copy(update={"id": "d4", "confidence": 0.9, "box": FAR_BOX})
LAPTOP = DetectedObject(
    id="d1",
    label="laptop",
    category_hint=ItemCategory.ELECTRONICS,
    confidence=0.88,
    box=DetectionBox(x=0.16, y=0.49, width=0.14, height=0.27),
)
BED = DetectedObject(
    id="d3", label="bed", confidence=0.87, box=DetectionBox(x=0.0, y=0.2, width=1.0, height=0.8)
)
PHOTO = DetectionResult(
    status=DetectionStatus.OK,
    model="fake_yolox",
    model_sha256="0123456789ab",
    latency_ms=7,
    objects=[LAPTOP, BED, BAG, OTHER_BAG],
    suggested_category=ItemCategory.ELECTRONICS,
)


def test_every_other_object_is_dropped() -> None:
    near = DetectionBox(x=0.44, y=0.27, width=0.17, height=0.27)  # from the larger photo
    kept = only_chosen(PHOTO, "backpack", near)
    assert kept is not None
    assert kept.objects == [BAG]  # not the more confident bag elsewhere
    assert kept.suggested_category is ItemCategory.BAGS
    DetectionResult.model_validate(kept.model_dump())  # still a consistent result


@pytest.mark.parametrize(
    ("result", "label", "box"),
    [
        (PHOTO, None, BAG_BOX),  # a hand-drawn box
        (PHOTO, "umbrella", BAG_BOX),  # not detected again
        (PHOTO, "laptop", BAG_BOX),  # detected, but somewhere else
        (UNAVAILABLE, "backpack", BAG_BOX),
    ],
)
def test_nothing_is_kept_without_a_matching_detection(
    result: DetectionResult, label: str | None, box: DetectionBox
) -> None:
    assert only_chosen(result, label, box) is None


@pytest.mark.parametrize(
    ("label", "known"), [("backpack", True), ("person", False), ("wallet", False)]
)
def test_only_the_detectors_own_object_labels_are_known(label: str, known: bool) -> None:
    assert is_object_label(label) is known
