"""Local object detection results (architecture section 8.6, amendment Y1).

Detection runs only on the backend, on the server's own CPU. These models describe what
the backend reports. Clients never send them, so there is deliberately no write model
here: a detection supplied by a client is never trusted.

A confidence is the detector's own score, rounded to two decimals. It is not a calibrated
probability, and a detection is a hint, never proof of a match or of ownership.
"""

from typing import Annotated, Self

from pydantic import AfterValidator, Field, model_validator

from findback_contracts.common import ReadModel
from findback_contracts.enums import DetectionStatus, ItemCategory
from findback_contracts.limits import (
    DETECTION_CHECKSUM_LENGTH,
    DETECTION_ID_MAX,
    DETECTION_LABEL_MAX,
    DETECTION_MODEL_NAME_MAX,
    DETECTIONS_MAX,
)

# The only label that may never be reported as an object (section 8.6, privacy).
PERSON_LABEL = "person"
# Float sums such as 0.7 + 0.3 may land a hair above 1.
_EDGE_TOLERANCE = 1e-9


def _two_decimals(value: float) -> float:
    return round(value, 2)


Position = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
Extent = Annotated[float, Field(gt=0.0, le=1.0, allow_inf_nan=False)]
Confidence = Annotated[
    float, Field(ge=0.0, le=1.0, allow_inf_nan=False), AfterValidator(_two_decimals)
]


class DetectionBox(ReadModel):
    """A rectangle as fractions (0 to 1) of the image's width and height."""

    x: Position
    y: Position
    width: Extent
    height: Extent

    @model_validator(mode="after")
    def _inside_the_image(self) -> Self:
        if self.x + self.width > 1.0 + _EDGE_TOLERANCE:
            raise ValueError("box extends past the right edge")
        if self.y + self.height > 1.0 + _EDGE_TOLERANCE:
            raise ValueError("box extends past the bottom edge")
        return self


class DetectedObject(ReadModel):
    """One object the detector found. Never a person.

    ``id`` (``d1``, ``d2``, ...) is unique within one result. It is ``None`` only on items
    stored before identifiers existed.
    """

    id: Annotated[str, Field(max_length=DETECTION_ID_MAX, pattern=r"^d[1-9][0-9]*$")] | None = None
    label: Annotated[
        str, Field(min_length=1, max_length=DETECTION_LABEL_MAX, pattern=r"^[a-z]+( [a-z]+)*$")
    ]
    category_hint: ItemCategory | None = None
    confidence: Confidence
    box: DetectionBox

    @model_validator(mode="after")
    def _never_a_person(self) -> Self:
        if self.label == PERSON_LABEL:
            raise ValueError("person detections are never reported as objects")
        return self


class DetectionResult(ReadModel):
    """What one detection run reports.

    ``unavailable`` means detection did not run (disabled, no verified model, or failed):
    it carries no objects and no suggestion. ``ok`` names the model that ran.
    """

    status: DetectionStatus
    model: Annotated[str, Field(min_length=1, max_length=DETECTION_MODEL_NAME_MAX)] | None = None
    model_sha256: (
        Annotated[str, Field(pattern=rf"^[0-9a-f]{{{DETECTION_CHECKSUM_LENGTH}}}$")] | None
    ) = None
    latency_ms: Annotated[int, Field(ge=0)] | None = None
    objects: Annotated[list[DetectedObject], Field(max_length=DETECTIONS_MAX)] = Field(
        default_factory=list
    )
    suggested_category: ItemCategory | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is DetectionStatus.UNAVAILABLE:
            if self.objects or self.suggested_category is not None:
                raise ValueError("an unavailable result carries no objects or suggestion")
            return self
        if self.model is None or self.model_sha256 is None or self.latency_ms is None:
            raise ValueError("an ok result names its model, checksum and latency")
        ids = [found.id for found in self.objects if found.id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("detection identifiers must be unique")
        hints = {found.category_hint for found in self.objects}
        if self.suggested_category is not None and self.suggested_category not in hints:
            raise ValueError("the suggested category must come from a detected object")
        return self


UNAVAILABLE = DetectionResult(status=DetectionStatus.UNAVAILABLE)
