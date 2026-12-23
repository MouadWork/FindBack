"""Photo privacy check and redaction (architecture section 8.4).

Stateless: the check token carries the result of ``check`` to ``redact``, and the
approval token carries the exported thumbnail to ``ItemService``. Nothing is stored or
cached, and image data never reaches a log or an error.

The check uses local AI only. Without a complete, usable answer the result is
``unavailable``, never ``ok``: the user then has to review the photo alone, with the
detected regions as advice only. A review is required in every case.

Local object detection (section 8.6, V3) runs in the same image job. Its result is
returned, never stored, and never changes the check result: detection is a hint, not a
privacy check. Person boxes become advisory blur suggestions and are never listed.
"""

import base64
import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from PIL import Image

from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.results import SensitiveCheckResult
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.describe_photo import describe_photo
from findback_backend.ai.tasks.sensitive_check import check_photo
from findback_backend.domain.actor import Actor
from findback_backend.imaging.decode import (
    DETAIL_DIMENSION,
    MAX_DIMENSION,
    InvalidImageError,
    decode_photo,
)
from findback_backend.imaging.detectors import RegionKind, same_region, suggest_regions
from findback_backend.imaging.export import ThumbnailTooLargeError, export_jpeg
from findback_backend.imaging.redact import Box, RegionOutsideImageError, blur_regions
from findback_backend.policies.decision import DenyReason
from findback_backend.security.photo_tokens import (
    THUMBNAIL_PREFIX,
    InvalidPhotoTokenError,
    issue_approval_token,
    issue_check_token,
    open_check_token,
    verify_approval,
)
from findback_backend.security.tokens import TokenSigner
from findback_backend.services.errors import ServiceError
from findback_backend.vision.base import Inspection, ObjectDetector
from findback_backend.vision.labels import category_hint
from findback_backend.vision.null import NullDetector, NullReason
from findback_contracts.ai import DescribePhotoRequest, DescribePhotoResponse
from findback_contracts.detections import PERSON_LABEL, DetectionBox
from findback_contracts.enums import ItemCategory, PhotoCheckResult
from findback_contracts.errors import ErrorCode
from findback_contracts.limits import PHOTO_REGIONS_MAX
from findback_contracts.photos import (
    PhotoCheckResponse,
    PhotoRedactRequest,
    PhotoRedactResponse,
    PhotoRegion,
    SuggestedRegion,
)

REVIEW_ADVICE: Final = (
    "The automatic privacy check is not available. Please review the photo and blur any "
    "faces, cards, or numbers manually."
)
ID_OR_CARD_ADVICE: Final = (
    "This photo seems to show an ID or a bank card. Such photos cannot be posted."
)
# The AI looks at the same 640 px image the regions refer to, barely compressed.
AI_IMAGE_MAX_BYTES: Final = 2_000_000


@dataclass(frozen=True)
class PreparedPhoto:
    """The image work of a check, done before the AI call."""

    image: Image.Image
    regions: list[tuple[RegionKind, Box]]
    inspection: Inspection


OBJECT_OVERLAP: Final = 0.5  # a "card" this close to a detected object is that object
FOCUS_MARGIN: Final = 0.15  # context kept around the chosen object, per side
FOCUS_MIN_PIXELS: Final = 24  # a smaller crop says nothing; the whole thumbnail is used


def focused(approved_jpeg: bytes, box: DetectionBox) -> bytes:
    """The approved thumbnail cropped to ``box`` plus a margin, as a clean JPEG.

    Only pixels of the already approved, blurred thumbnail are kept, so the AI can see
    nothing that the user did not approve. A box too small to show anything leaves the
    thumbnail whole.
    """
    with Image.open(io.BytesIO(approved_jpeg)) as image:
        width, height = image.size
        mx, my = box.width * FOCUS_MARGIN, box.height * FOCUS_MARGIN
        left = max(0, round((box.x - mx) * width))
        top = max(0, round((box.y - my) * height))
        right = min(width, round((box.x + box.width + mx) * width))
        bottom = min(height, round((box.y + box.height + my) * height))
        if right - left < FOCUS_MIN_PIXELS or bottom - top < FOCUS_MIN_PIXELS:
            return approved_jpeg
        try:
            return export_jpeg(image.crop((left, top, right, bottom)))
        except ThumbnailTooLargeError:  # cannot happen for a crop of a thumbnail; be safe
            return approved_jpeg


def _refused(rule: str, code: ErrorCode) -> ServiceError:
    return ServiceError(DenyReason.INVALID_REQUEST, rule, code)


def _decoded(photo: bytes, rule: str, limit: int = MAX_DIMENSION) -> Image.Image:
    try:
        return decode_photo(photo, limit)
    except InvalidImageError:
        raise _refused(rule, ErrorCode.INVALID_IMAGE) from None


def pixel_boxes(boxes: Iterable[DetectionBox], width: int, height: int) -> list[Box]:
    """Fractional boxes as pixel rectangles of the resized image, never empty or outside."""
    found: list[Box] = []
    for box in boxes:
        x, y = int(box.x * width), int(box.y * height)
        right = min(width, max(x + 1, round((box.x + box.width) * width)))
        bottom = min(height, max(y + 1, round((box.y + box.height) * height)))
        if x < width and y < height:
            found.append(Box(x, y, right - x, bottom - y))
    return found


def person_regions(inspection: Inspection, width: int, height: int) -> list[Box]:
    """Person boxes as pixel rectangles of the resized image, for blur suggestions."""
    return pixel_boxes(inspection.people, width, height)


def blur_suggestions(image: Image.Image, inspection: Inspection) -> list[tuple[RegionKind, Box]]:
    """Areas the user may want to blur, people first.

    A laptop, a book or a phone is card-shaped too: a "card" that is the same rectangle as a
    detected object is that object, so it is not suggested.
    """
    width, height = image.size
    objects = pixel_boxes((found.box for found in inspection.result.objects), width, height)
    suggestions: list[tuple[RegionKind, Box]] = [
        ("person", box) for box in person_regions(inspection, width, height)
    ]
    for kind, box in suggest_regions(image):
        if kind == "card" and any(same_region(box, found, OBJECT_OVERLAP) for found in objects):
            continue
        suggestions.append((kind, box))
    return suggestions[:PHOTO_REGIONS_MAX]


def _boxes(regions: Sequence[PhotoRegion]) -> list[Box]:
    return [Box(r.x, r.y, r.width, r.height) for r in regions]


def _verdict(found: SensitiveCheckResult) -> PhotoCheckResult:
    if found.is_id_or_bank_card:
        return PhotoCheckResult.ID_OR_CARD
    return PhotoCheckResult.SENSITIVE if found.has_sensitive_data else PhotoCheckResult.OK


class PhotoService:
    def __init__(
        self,
        signer: TokenSigner,
        ai: AIRouters,
        detector: ObjectDetector | None = None,
    ) -> None:
        self._signer = signer
        self._ai = ai
        self._detector = detector or NullDetector(NullReason.DISABLED)

    def prepare(self, photo: bytes) -> PreparedPhoto:
        """The CPU-bound part of ``check``, so that an image job never waits for an AI."""
        image = _decoded(photo, "photos.check.valid_image")
        # The detector gets its own sharper copy: boxes are fractions, so they fit both.
        inspection = self._detector.inspect(
            _decoded(photo, "photos.check.valid_image", DETAIL_DIMENSION)
        )
        return PreparedPhoto(image, blur_suggestions(image, inspection), inspection)

    def check(self, actor: Actor, photo: bytes, prepared: PreparedPhoto) -> PhotoCheckResponse:
        """``POST /photos/check``. ``prepared`` is ``prepare(photo)``."""
        image = prepared.image
        found: SensitiveCheckResult | None = None
        try:
            found = check_photo(self._ai, export_jpeg(image, AI_IMAGE_MAX_BYTES))
            result = _verdict(found)
            blocked = result is PhotoCheckResult.ID_OR_CARD
            advice = ID_OR_CARD_ADVICE if blocked else found.advice
        except AIUnavailableError:
            result, advice = PhotoCheckResult.UNAVAILABLE, REVIEW_ADVICE
        return PhotoCheckResponse(
            result=result,
            check_token=issue_check_token(self._signer, actor.uid, photo, result),
            width=image.width,
            height=image.height,
            detected_items=list(found.detected_items) if found else [],
            advice=advice,
            suggested_regions=[
                SuggestedRegion(kind=kind, **box._asdict()) for kind, box in prepared.regions
            ],
            source=found.source if found else None,
            model=found.model if found else None,
            latency_ms=found.latency_ms if found else None,
            detection=prepared.inspection.result,
        )

    def describe(self, actor: Actor, request: DescribePhotoRequest) -> DescribePhotoResponse:
        """``POST /photos/describe``: only for the thumbnail this user had approved."""
        try:
            jpeg = verify_approval(
                self._signer, request.approval_token, actor.uid, request.thumbnail_data_url
            )
        except InvalidPhotoTokenError:
            raise _refused("photos.describe.approved", ErrorCode.THUMBNAIL_NOT_APPROVED) from None
        focus = request.focus
        label: str | None = None
        hint: ItemCategory | None = None
        if focus is not None:
            label = focus.label
            if label is not None:  # None: a box the user drew
                try:
                    hint = category_hint(label)  # only this detector's own labels
                except KeyError:
                    label = PERSON_LABEL  # refused below, like a person
                if label == PERSON_LABEL:
                    raise _refused("photos.describe.focus_label", ErrorCode.VALIDATION_FAILED)
            jpeg = focused(jpeg, focus.box)
        try:
            return describe_photo(
                self._ai,
                jpeg,
                cloud_consent=request.cloud_consent,
                focus_label=label,
                cropped=focus is not None,
                category_hint=hint,
            )
        except AIUnavailableError:
            raise _refused("photos.describe.ai", ErrorCode.TEMPORARILY_UNAVAILABLE) from None

    def redact(
        self, actor: Actor, photo: bytes, request: PhotoRedactRequest
    ) -> PhotoRedactResponse:
        """``POST /photos/redact``. ``request`` already states that the user reviewed it."""
        try:
            result = open_check_token(self._signer, request.check_token, actor.uid, photo)
        except InvalidPhotoTokenError:
            raise _refused("photos.redact.check_token", ErrorCode.PHOTO_CHECK_INVALID) from None
        if result is PhotoCheckResult.ID_OR_CARD:
            raise _refused("photos.redact.no_id_or_card", ErrorCode.ID_OR_CARD_BLOCKED)
        image = _decoded(photo, "photos.redact.valid_image")
        try:
            thumbnail = export_jpeg(blur_regions(image, _boxes(request.regions)))
        except RegionOutsideImageError:
            raise _refused("photos.redact.regions_inside", ErrorCode.VALIDATION_FAILED) from None
        except ThumbnailTooLargeError:
            raise _refused("photos.redact.thumbnail_size", ErrorCode.THUMBNAIL_TOO_LARGE) from None
        return PhotoRedactResponse(
            thumbnail_data_url=THUMBNAIL_PREFIX + base64.b64encode(thumbnail).decode("ascii"),
            approval_token=issue_approval_token(self._signer, actor.uid, thumbnail, result),
        )
