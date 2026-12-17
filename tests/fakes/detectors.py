"""A scripted object detector (architecture section 8.6). No model, no OpenCV DNN."""

from PIL import Image

from findback_backend.vision.base import Inspection, ObjectDetector
from findback_contracts.detections import DetectedObject, DetectionBox, DetectionResult
from findback_contracts.enums import DetectionStatus, ItemCategory

BACKPACK = DetectedObject(
    label="backpack",
    category_hint=ItemCategory.BAGS,
    confidence=0.81,
    box=DetectionBox(x=0.1, y=0.2, width=0.5, height=0.6),
)
FOUND = DetectionResult(
    status=DetectionStatus.OK,
    model="fake_yolox",
    model_sha256="0123456789ab",
    latency_ms=7,
    objects=[BACKPACK],
    suggested_category=ItemCategory.BAGS,
)
PERSON_BOX = DetectionBox(x=0.5, y=0.25, width=0.25, height=0.5)


class ScriptedDetector(ObjectDetector):
    """Returns ``result`` (and ``people``) and records the size of every image it saw."""

    def __init__(
        self, result: DetectionResult = FOUND, people: tuple[DetectionBox, ...] = ()
    ) -> None:
        self.result = result
        self.people = people
        self.seen: list[tuple[int, int]] = []

    def detect(self, image: Image.Image) -> DetectionResult:
        return self.inspect(image).result

    def inspect(self, image: Image.Image) -> Inspection:
        self.seen.append(image.size)
        return Inspection(self.result, self.people)
