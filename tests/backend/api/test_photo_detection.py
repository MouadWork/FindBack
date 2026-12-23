"""Object detection in ``POST /photos/check`` (architecture section 8.6, V3).

The real app and image pipeline with a scripted detector: detections are returned with
the check, never stored, never decide the check result, and people only ever become
advisory blur suggestions.
"""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from findback_backend.api.container import ServiceContainer
from findback_backend.domain.actor import Actor
from findback_backend.imaging.decode import DETAIL_DIMENSION, MAX_DIMENSION, fitted_size
from findback_backend.main import create_app
from findback_backend.security.tokens import TokenSigner
from findback_backend.services.photos import person_regions
from findback_backend.settings import Environment
from findback_backend.vision.base import Inspection
from findback_contracts.detections import UNAVAILABLE, DetectionBox
from findback_contracts.enums import DetectionStatus, PhotoCheckResult
from findback_contracts.photos import PhotoCheckResponse
from tests._factories import settings_for
from tests.fakes.actors import FakeVerifier, auth_headers
from tests.fakes.clock import FakeClock
from tests.fakes.detectors import FOUND, PERSON_BOX, ScriptedDetector
from tests.fakes.images import encoded, photo

CHECK = "/api/v1/photos/check"
AMINE = Actor.create("u-amine", "Amine")


def client(detector: ScriptedDetector | None) -> TestClient:
    def no_firestore(_settings: object) -> Any:
        raise AssertionError("the photo routes must not need Firestore")

    settings = settings_for(Environment.PROD)
    signer = TokenSigner({"k1": b"p" * 32}, "k1", clock=FakeClock())
    services = ServiceContainer(
        settings, client_factory=no_firestore, token_signer=signer, detector=detector
    )
    app = create_app(
        settings, verifier=FakeVerifier([AMINE]), services=services, token_signer=signer
    )
    return TestClient(app)


def check(api: TestClient, width: int = 800, height: int = 600) -> dict[str, Any]:
    response = api.post(
        CHECK,
        files={"photo": ("a.jpg", encoded(photo(width, height)))},
        headers=auth_headers(AMINE),
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_without_a_detector_the_check_reports_detection_unavailable() -> None:
    body = check(client(None))  # the settings leave detection disabled
    assert body["detection"] == {
        "status": "unavailable",
        "model": None,
        "modelSha256": None,
        "latencyMs": None,
        "objects": [],
        "suggestedCategory": None,
    }


def test_detections_are_returned_with_the_check_but_do_not_decide_it() -> None:
    detector = ScriptedDetector()
    body = check(client(detector))
    parsed = PhotoCheckResponse.model_validate(body)
    assert parsed.detection == FOUND
    # No AI is configured: the check is still unavailable, whatever was detected.
    assert parsed.result is PhotoCheckResult.UNAVAILABLE
    # The detector saw the decoded photo once, with more detail than the stored thumbnail
    # will have (at most 1280 px), and never enlarged.
    (seen,) = detector.seen
    assert (parsed.width, parsed.height) == fitted_size(*seen)
    assert max(parsed.width, parsed.height) <= MAX_DIMENSION < max(seen) <= DETAIL_DIMENSION


def test_people_become_blur_suggestions_and_are_never_listed() -> None:
    detector = ScriptedDetector(people=(PERSON_BOX,))
    body = check(client(detector), 800, 600)
    width, height = body["width"], body["height"]
    assert body["suggestedRegions"][0] == {
        "x": int(0.5 * width),
        "y": int(0.25 * height),
        "width": round(0.75 * width) - int(0.5 * width),
        "height": round(0.75 * height) - int(0.25 * height),
        "kind": "person",
    }
    assert "person" not in json.dumps(body["detection"])


def test_an_unavailable_detector_changes_nothing_else() -> None:
    plain = check(client(None))
    unavailable = check(client(ScriptedDetector(UNAVAILABLE)))
    for body in (plain, unavailable):
        body.pop("checkToken")
    assert plain == unavailable
    assert unavailable["detection"]["status"] == DetectionStatus.UNAVAILABLE.value


# --- person_regions ----------------------------------------------------------------


def _people(*boxes: DetectionBox) -> Inspection:
    return Inspection(UNAVAILABLE, boxes)


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        (DetectionBox(x=0.0, y=0.0, width=1.0, height=1.0), (0, 0, 640, 480)),
        (DetectionBox(x=0.25, y=0.5, width=0.5, height=0.5), (160, 240, 320, 240)),
        # A sliver still gives at least one pixel.
        (DetectionBox(x=0.5, y=0.5, width=0.0001, height=0.0001), (320, 240, 1, 1)),
        # Right on the far edge: clipped to the last pixel.
        (DetectionBox(x=0.999, y=0.999, width=0.001, height=0.001), (639, 479, 1, 1)),
    ],
)
def test_person_boxes_become_pixel_regions_inside_the_image(
    box: DetectionBox, expected: tuple[int, int, int, int]
) -> None:
    (region,) = person_regions(_people(box), 640, 480)
    assert tuple(region) == expected
    assert region.x + region.width <= 640
    assert region.y + region.height <= 480


def test_a_box_starting_at_the_far_edge_is_dropped() -> None:
    edge = DetectionBox(x=1.0, y=0.0, width=1e-10, height=0.5)  # allowed by the tolerance
    assert person_regions(_people(edge), 640, 480) == []


def test_no_people_no_regions() -> None:
    assert person_regions(Inspection(FOUND), 640, 480) == []
