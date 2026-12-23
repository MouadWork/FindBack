"""Photo pipeline response contracts (architecture section 8.4).

Uploads are multipart forms: the file ``photo`` plus, for ``/photos/redact``, the text
fields of ``PhotoRedactRequest``. The signed token formats are in
``findback_backend.security.photo_tokens``.
"""

import json
from typing import Annotated, Literal

from pydantic import Field, field_validator

from findback_contracts.ai import AIResult
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.detections import UNAVAILABLE, DetectionResult
from findback_contracts.enums import PhotoCheckResult
from findback_contracts.limits import PHOTO_REGIONS_MAX

# Far beyond any real image; keeps region arithmetic small.
Coordinate = Annotated[int, Field(strict=True, ge=0, le=10_000)]
Length = Annotated[int, Field(strict=True, ge=1, le=10_000)]


class Region(ReadModel):
    """A rectangle in the resized (at most 640 px) image, in pixels."""

    x: int
    y: int
    width: int
    height: int


class SuggestedRegion(Region):
    """An area the server suggests to blur, and why. Advice only: nothing is blurred by it."""

    kind: Literal["person", "face", "code", "card"] | None = None


class PhotoCheckResponse(AIResult):
    """``POST /photos/check``. Suggested regions are advisory only.

    ``width`` and ``height`` are the size of the resized image the regions refer to.
    ``detection`` is what local object detection found on this photo (section 8.6). It is
    transient: nothing of it is stored, and only the approved thumbnail is detected again
    when the item is saved. People are never listed; where a person was seen, the area is
    added to ``suggested_regions`` as a blur suggestion.
    """

    result: PhotoCheckResult
    check_token: str
    width: int
    height: int
    detected_items: list[str] = Field(default_factory=list)
    advice: str = ""
    suggested_regions: list[SuggestedRegion] = Field(default_factory=list)
    detection: DetectionResult = UNAVAILABLE


class PhotoRegion(WriteModel):
    """A rectangle to blur, in pixels of the resized image."""

    x: Coordinate
    y: Coordinate
    width: Length
    height: Length


class PhotoRedactRequest(WriteModel):
    """Text fields of ``POST /photos/redact``. ``regions`` is sent as a JSON array."""

    check_token: str
    regions: Annotated[list[PhotoRegion], Field(max_length=PHOTO_REGIONS_MAX)]
    reviewed: Literal[True]

    @field_validator("regions", mode="before")
    @classmethod
    def _regions_from_json(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except RecursionError:
            raise ValueError("regions are nested too deeply") from None

    @field_validator("reviewed", mode="before")
    @classmethod
    def _reviewed_from_text(cls, value: object) -> object:
        return True if value == "true" else value


class PhotoRedactResponse(ReadModel):
    """``POST /photos/redact``: the blurred thumbnail and its approval token."""

    thumbnail_data_url: str
    approval_token: str
