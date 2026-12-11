"""Photo pipeline response contracts (architecture section 8.4).

Only what the architecture fixes is defined here. Uploads are multipart forms, and
the signed token formats belong to Phase 7.
"""

from pydantic import Field

from findback_contracts.ai import AIResult
from findback_contracts.common import ReadModel
from findback_contracts.enums import PhotoCheckResult


class Region(ReadModel):
    """A rectangle in the resized (at most 640 px) image, in pixels."""

    x: int
    y: int
    width: int
    height: int


class PhotoCheckResponse(AIResult):
    """``POST /photos/check``. Suggested regions are advisory only."""

    result: PhotoCheckResult
    check_token: str
    detected_items: list[str] = Field(default_factory=list)
    advice: str = ""
    suggested_regions: list[Region] = Field(default_factory=list)


class PhotoRedactResponse(ReadModel):
    """``POST /photos/redact``: the blurred thumbnail and its approval token."""

    thumbnail_data_url: str
    approval_token: str
