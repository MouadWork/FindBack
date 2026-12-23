"""Detection result contracts (architecture section 8.6, amendment Y1)."""

from typing import Any

import pytest
from pydantic import ValidationError

from findback_contracts.detections import (
    PERSON_LABEL,
    UNAVAILABLE,
    DetectedObject,
    DetectionBox,
    DetectionResult,
)
from findback_contracts.enums import DetectionStatus, ItemCategory
from findback_contracts.limits import DETECTIONS_MAX

BOX = {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4}


def obj(**overrides: Any) -> dict[str, Any]:
    return {
        "label": "backpack",
        "categoryHint": "bags",
        "confidence": 0.87,
        "box": BOX,
    } | overrides


def ok(**overrides: Any) -> dict[str, Any]:
    return {
        "status": "ok",
        "model": "yolox-tiny",
        "modelSha256": "0123456789ab",
        "latencyMs": 42,
        "objects": [obj()],
        "suggestedCategory": "bags",
    } | overrides


# --- Boxes -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "box",
    [
        {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0},
        {"x": 0.7, "y": 0.0, "width": 0.3, "height": 0.5},  # 0.7 + 0.3 is a hair above 1
        {"x": 1.0 - 1e-12, "y": 0.5, "width": 1e-12, "height": 0.5},
    ],
)
def test_boxes_inside_the_image_are_accepted(box: dict[str, float]) -> None:
    DetectionBox.model_validate(box)


@pytest.mark.parametrize(
    ("box", "message"),
    [
        ({"x": -0.01, "y": 0.0, "width": 0.5, "height": 0.5}, "greater than or equal to 0"),
        ({"x": 0.0, "y": 1.01, "width": 0.5, "height": 0.5}, "less than or equal to 1"),
        ({"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.5}, "greater than 0"),
        ({"x": 0.0, "y": 0.0, "width": 0.5, "height": -0.2}, "greater than 0"),
        ({"x": 0.0, "y": 0.0, "width": 1.5, "height": 0.5}, "less than or equal to 1"),
        ({"x": 0.6, "y": 0.0, "width": 0.5, "height": 0.5}, "past the right edge"),
        ({"x": 0.0, "y": 0.6, "width": 0.5, "height": 0.5}, "past the bottom edge"),
        ({"x": float("nan"), "y": 0.0, "width": 0.5, "height": 0.5}, "finite number"),
        ({"x": 0.0, "y": 0.0, "width": float("inf"), "height": 0.5}, "finite number"),
    ],
)
def test_boxes_outside_zero_to_one_are_refused(box: dict[str, float], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        DetectionBox.model_validate(box)


def test_pixel_coordinates_are_refused() -> None:
    with pytest.raises(ValidationError):
        DetectionBox.model_validate({"x": 12, "y": 40, "width": 200, "height": 100})


# --- Objects -----------------------------------------------------------------------


def test_object_fields_and_camel_case_names() -> None:
    found = DetectedObject.model_validate(obj())
    assert found.label == "backpack"
    assert found.category_hint is ItemCategory.BAGS
    assert found.confidence == 0.87
    assert found.id is None  # items stored before objects had ids
    assert found.model_dump(mode="json") == obj(id=None)


@pytest.mark.parametrize(("raw", "shown"), [(0.876, 0.88), (0.0, 0.0), (1.0, 1.0), (0.999, 1.0)])
def test_confidence_is_rounded_to_two_decimals(raw: float, shown: float) -> None:
    assert DetectedObject.model_validate(obj(confidence=raw)).confidence == shown


@pytest.mark.parametrize("confidence", [-0.01, 1.01, 87, float("nan"), float("inf"), "high"])
def test_confidence_outside_zero_to_one_is_refused(confidence: object) -> None:
    with pytest.raises(ValidationError):
        DetectedObject.model_validate(obj(confidence=confidence))


def test_an_object_may_have_no_category_hint() -> None:
    assert DetectedObject.model_validate(obj(label="car", categoryHint=None)).category_hint is None


@pytest.mark.parametrize(
    "label", ["", "Backpack", "back-pack", " backpack", "backpack ", "a  b", "x" * 41, "<b>"]
)
def test_labels_are_plain_lowercase_words(label: str) -> None:
    with pytest.raises(ValidationError):
        DetectedObject.model_validate(obj(label=label))


def test_a_person_is_never_an_object() -> None:
    with pytest.raises(ValidationError, match="person detections are never reported"):
        DetectedObject.model_validate(obj(label=PERSON_LABEL, categoryHint=None))


def test_an_unknown_category_hint_is_refused() -> None:
    with pytest.raises(ValidationError):
        DetectedObject.model_validate(obj(categoryHint="wallets"))


# --- Results -----------------------------------------------------------------------


def test_an_ok_result_round_trips() -> None:
    result = DetectionResult.model_validate(ok())
    assert result.status is DetectionStatus.OK
    assert result.model_sha256 == "0123456789ab"
    assert result.latency_ms == 42
    assert DetectionResult.model_validate(result.model_dump(mode="json")) == result


def test_an_ok_result_may_find_nothing() -> None:
    result = DetectionResult.model_validate(ok(objects=[], suggestedCategory=None))
    assert result.objects == []


def test_the_unavailable_constant() -> None:
    assert UNAVAILABLE.status is DetectionStatus.UNAVAILABLE
    assert UNAVAILABLE.objects == []
    assert UNAVAILABLE.suggested_category is None
    assert UNAVAILABLE.model is None
    assert UNAVAILABLE.model_dump(mode="json") == {
        "status": "unavailable",
        "model": None,
        "modelSha256": None,
        "latencyMs": None,
        "objects": [],
        "suggestedCategory": None,
    }


@pytest.mark.parametrize(
    "overrides",
    [{"objects": [obj()], "suggestedCategory": None}, {"suggestedCategory": "bags"}],
)
def test_an_unavailable_result_carries_nothing(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="carries no objects"):
        DetectionResult.model_validate({"status": "unavailable"} | overrides)


@pytest.mark.parametrize("missing", ["model", "modelSha256", "latencyMs"])
def test_an_ok_result_names_its_model(missing: str) -> None:
    with pytest.raises(ValidationError, match="names its model"):
        DetectionResult.model_validate(ok(**{missing: None}))


def test_the_suggestion_must_come_from_an_object() -> None:
    with pytest.raises(ValidationError, match="must come from a detected object"):
        DetectionResult.model_validate(ok(suggestedCategory="books"))


def test_object_ids_are_unique_in_one_result() -> None:
    found = DetectionResult.model_validate(ok(objects=[obj(id="d1"), obj(id="d2")]))
    assert [o.id for o in found.objects] == ["d1", "d2"]
    with pytest.raises(ValidationError):
        DetectionResult.model_validate(ok(objects=[obj(id="d1"), obj(id="d1")]))
    with pytest.raises(ValidationError):
        DetectedObject.model_validate(obj(id="<b>1</b>"))


def test_at_most_the_maximum_number_of_objects() -> None:
    assert len(DetectionResult.model_validate(ok(objects=[obj()] * DETECTIONS_MAX)).objects) == 25
    with pytest.raises(ValidationError, match="at most 25"):
        DetectionResult.model_validate(ok(objects=[obj()] * (DETECTIONS_MAX + 1)))


@pytest.mark.parametrize(
    "checksum", ["0123456789AB", "0123456789a", "0123456789abc", "0" * 64, "zzzzzzzzzzzz"]
)
def test_only_the_short_lowercase_checksum_is_accepted(checksum: str) -> None:
    with pytest.raises(ValidationError):
        DetectionResult.model_validate(ok(modelSha256=checksum))


@pytest.mark.parametrize("field", [{"model": ""}, {"model": "m" * 81}, {"latencyMs": -1}])
def test_model_name_and_latency_limits(field: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        DetectionResult.model_validate(ok(**field))


def test_results_are_frozen() -> None:
    with pytest.raises(ValidationError):
        UNAVAILABLE.status = DetectionStatus.OK  # type: ignore[misc]
