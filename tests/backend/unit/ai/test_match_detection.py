"""M5: detected labels as public hints for AI match ranking (sections 8.5 and 8.6).

Labels detected on approved thumbnails are added to the public fields the AI sees, with
the overlap between source and candidate. They never rank anything without an AI, and
items without a detection are sent exactly as before.
"""

import json
import re
from dataclasses import replace
from typing import Any

import pytest

from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks import match_rank
from findback_backend.ai.tasks.match_rank import detected_labels, object_overlap
from findback_contracts.detections import UNAVAILABLE, DetectedObject, DetectionBox, DetectionResult
from findback_contracts.enums import DetectionStatus, ItemCategory
from tests.backend.unit.policies._samples import found_item, lost_item
from tests.fakes.ai import DOWN, FakeCloud, FakeLocal, routers

MATCHES = {"matches": [{"itemId": "lost1", "tier": "possible", "reason": "r", "differences": "d"}]}
BOX = DetectionBox(x=0.1, y=0.1, width=0.5, height=0.5)
BASE_FIELDS = {"id", "type", "title", "category", "color", "description", "campusArea", "date"}


def detection(*labels: str) -> DetectionResult:
    objects = [
        DetectedObject(label=label, category_hint=None, confidence=0.5, box=BOX) for label in labels
    ]
    return DetectionResult(
        status=DetectionStatus.OK,
        model="yolox_tiny",
        model_sha256="0123456789ab",
        latency_ms=5,
        objects=objects,
    )


def data(request: AIRequest, index: int) -> Any:
    part = request.parts[index]
    assert isinstance(part, TextPart)
    assert part.sensitivity is Sensitivity.PUBLIC
    found = re.fullmatch(r"<untrusted_([a-z_]+)>\n([^\n]*)\n</untrusted_\1>", part.text)
    assert found, part.text
    return json.loads(found[2])


def sent(source_labels: tuple[str, ...], *candidates: tuple[str, ...]) -> AIRequest:
    local = FakeLocal(lambda _request: json.dumps(MATCHES))
    source = replace(found_item(), detection=detection(*source_labels) if source_labels else None)
    items = [
        replace(lost_item(), id=f"lost{n}", detection=detection(*labels) if labels else None)
        for n, labels in enumerate(candidates, start=1)
    ]
    match_rank.rank_matches(routers(local), source, items)
    (request,) = local.requests
    return request


def test_items_without_detections_are_sent_exactly_as_before() -> None:
    request = sent((), ())
    assert set(data(request, 0)) == BASE_FIELDS
    assert set(data(request, 1)[0]) == BASE_FIELDS


def test_detected_labels_and_their_overlap_are_sent_as_public_hints() -> None:
    request = sent(("backpack", "umbrella"), ("backpack", "book", "backpack"), ("cup",), ())
    source = data(request, 0)
    assert source["detectedObjects"] == ["backpack", "umbrella"]
    assert "sharedDetectedObjects" not in source
    first, second, third = data(request, 1)
    assert first["detectedObjects"] == ["backpack", "book"]
    assert first["sharedDetectedObjects"] == ["backpack"]
    assert first["detectedObjectOverlap"] == 0.33  # 1 shared of 3 labels
    assert second["sharedDetectedObjects"] == []
    assert second["detectedObjectOverlap"] == 0.0
    assert set(third) == BASE_FIELDS
    assert "weak hints" in request.instructions


def test_a_candidate_without_a_source_detection_gets_no_overlap() -> None:
    request = sent((), ("backpack",))
    (candidate,) = data(request, 1)
    assert candidate["detectedObjects"] == ["backpack"]
    assert "sharedDetectedObjects" not in candidate
    assert "detectedObjectOverlap" not in candidate


def test_hints_may_go_to_the_cloud_like_the_other_public_fields() -> None:
    cloud = FakeCloud(MATCHES)
    source = replace(found_item(), detection=detection("backpack"))
    match_rank.rank_matches(routers(FakeLocal(DOWN), cloud), source, [lost_item()])
    (request,) = cloud.requests
    assert data(request, 0)["detectedObjects"] == ["backpack"]


def test_detections_never_rank_without_an_ai() -> None:
    source = replace(found_item(), detection=detection("backpack"))
    candidate = replace(lost_item(), detection=detection("backpack"))
    with pytest.raises(AIUnavailableError):
        match_rank.rank_matches(routers(FakeLocal(DOWN)), source, [candidate])


def test_detected_labels_only_come_from_an_ok_result() -> None:
    assert detected_labels(found_item()) == frozenset()
    assert detected_labels(replace(found_item(), detection=UNAVAILABLE)) == frozenset()
    labelled = replace(found_item(), detection=detection("book", "book", "laptop"))
    assert detected_labels(labelled) == {"book", "laptop"}


@pytest.mark.parametrize(
    ("source", "candidate", "expected"),
    [
        (set(), {"book"}, 0.0),
        ({"book"}, set(), 0.0),
        ({"book"}, {"book"}, 1.0),
        ({"book", "cup"}, {"cup", "laptop", "tie"}, 0.25),
        ({"a", "b", "c"}, {"a", "b"}, 0.67),
    ],
)
def test_object_overlap(source: set[str], candidate: set[str], expected: float) -> None:
    assert object_overlap(frozenset(source), frozenset(candidate)) == expected


def test_the_suggested_category_of_a_detection_is_never_sent() -> None:
    hinted = detection("backpack").model_copy(update={"suggested_category": ItemCategory.BAGS})
    local = FakeLocal(lambda _request: json.dumps(MATCHES))
    match_rank.rank_matches(routers(local), replace(found_item(), detection=hinted), [lost_item()])
    (request,) = local.requests
    shown = json.dumps(data(request, 0))
    assert "suggestedCategory" not in shown
    assert "confidence" not in shown
    assert "yolox" not in shown
