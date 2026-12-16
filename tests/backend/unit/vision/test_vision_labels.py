"""COCO labels and FindBack category hints (architecture section 8.6)."""

import pytest

from findback_backend.vision.labels import (
    COCO_CATEGORIES,
    COCO_LABELS,
    NEVER_REPORTED,
    category_hint,
    label_for_class,
    suggest_category,
)
from findback_contracts.detections import DetectedObject, DetectionBox
from findback_contracts.enums import ItemCategory

# The 80 COCO detection classes in the standard index order used by YOLOX.
STANDARD_COCO_80 = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
)  # fmt: skip

# Every class that gives a hint, reviewed one by one. All other classes give none.
EXPECTED_HINTS = {
    "backpack": ItemCategory.BAGS,
    "handbag": ItemCategory.BAGS,
    "suitcase": ItemCategory.BAGS,
    "laptop": ItemCategory.ELECTRONICS,
    "mouse": ItemCategory.ELECTRONICS,
    "remote": ItemCategory.ELECTRONICS,
    "keyboard": ItemCategory.ELECTRONICS,
    "cell phone": ItemCategory.ELECTRONICS,
    "hair drier": ItemCategory.ELECTRONICS,
    "book": ItemCategory.BOOKS,
    "tie": ItemCategory.CLOTHING,
    "umbrella": ItemCategory.ACCESSORIES,
    "frisbee": ItemCategory.SPORTS,
    "skis": ItemCategory.SPORTS,
    "snowboard": ItemCategory.SPORTS,
    "sports ball": ItemCategory.SPORTS,
    "kite": ItemCategory.SPORTS,
    "baseball bat": ItemCategory.SPORTS,
    "baseball glove": ItemCategory.SPORTS,
    "skateboard": ItemCategory.SPORTS,
    "surfboard": ItemCategory.SPORTS,
    "tennis racket": ItemCategory.SPORTS,
    "bicycle": ItemCategory.OTHER,
    "bottle": ItemCategory.OTHER,
    "cup": ItemCategory.OTHER,
    "scissors": ItemCategory.OTHER,
    "teddy bear": ItemCategory.OTHER,
    "toothbrush": ItemCategory.OTHER,
}


def test_labels_are_the_80_coco_classes_in_order() -> None:
    assert COCO_LABELS == STANDARD_COCO_80
    assert len(set(COCO_LABELS)) == 80


def test_every_label_is_reviewed() -> None:
    assert set(COCO_CATEGORIES) == set(COCO_LABELS)


def test_the_hints_are_exactly_the_reviewed_ones() -> None:
    hints = {label: hint for label, hint in COCO_CATEGORIES.items() if hint is not None}
    assert hints == EXPECTED_HINTS


@pytest.mark.parametrize("label", ["person", "car", "dog", "pizza", "chair", "tv", "knife"])
def test_non_belongings_give_no_hint(label: str) -> None:
    assert category_hint(label) is None


def test_people_are_never_reported_and_give_no_hint() -> None:
    assert {"person"} == NEVER_REPORTED
    assert category_hint("person") is None


def test_keys_are_not_a_coco_class() -> None:
    """COCO cannot find keys, wallets or ID cards: no class ever hints KEYS."""
    assert ItemCategory.KEYS not in set(COCO_CATEGORIES.values())
    for missing in ("keys", "wallet", "id card", "earbuds", "glasses", "charger"):
        assert missing not in COCO_CATEGORIES


def test_every_label_is_a_valid_object_label_except_person() -> None:
    box = DetectionBox(x=0.0, y=0.0, width=1.0, height=1.0)
    for label in COCO_LABELS:
        if label in NEVER_REPORTED:
            continue
        found = DetectedObject(
            label=label, category_hint=category_hint(label), confidence=0.5, box=box
        )
        assert found.label == label


def test_the_mapping_is_read_only() -> None:
    with pytest.raises(TypeError):
        COCO_CATEGORIES["car"] = ItemCategory.OTHER  # type: ignore[index]


def test_unknown_labels_raise() -> None:
    with pytest.raises(KeyError):
        category_hint("wallet")


@pytest.mark.parametrize(("index", "label"), [(0, "person"), (24, "backpack"), (79, "toothbrush")])
def test_class_indexes(index: int, label: str) -> None:
    assert label_for_class(index) == label


@pytest.mark.parametrize("index", [-1, 80, 1000])
def test_class_index_out_of_range(index: int) -> None:
    with pytest.raises(IndexError, match=f"no COCO class {index}"):
        label_for_class(index)


def _found(label: str, confidence: float) -> DetectedObject:
    box = DetectionBox(x=0.0, y=0.0, width=0.5, height=0.5)
    return DetectedObject(
        label=label, category_hint=category_hint(label), confidence=confidence, box=box
    )


def test_suggestion_is_the_most_confident_hint() -> None:
    objects = [_found("book", 0.4), _found("car", 0.99), _found("laptop", 0.8)]
    assert suggest_category(objects) is ItemCategory.ELECTRONICS


def test_the_first_hint_wins_a_tie() -> None:
    assert suggest_category([_found("book", 0.6), _found("laptop", 0.6)]) is ItemCategory.BOOKS


def test_no_suggestion_without_a_hint() -> None:
    assert suggest_category([]) is None
    assert suggest_category([_found("car", 0.9), _found("dog", 0.8)]) is None
