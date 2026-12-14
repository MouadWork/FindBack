"""Photo privacy check and redaction (architecture section 8.4).

Stateless: the check token carries the result of ``check`` to ``redact``, and the
approval token carries the exported thumbnail to ``ItemService``. Nothing is stored or
cached, and image data never reaches a log or an error.

Until the AI providers exist (Phase 8) every check is ``unavailable``: the user has to
review the photo, with the detected regions as advice only.
"""

import base64
from collections.abc import Sequence
from typing import Final

from PIL import Image

from findback_backend.domain.actor import Actor
from findback_backend.imaging.decode import InvalidImageError, decode_photo
from findback_backend.imaging.detectors import suggest_regions
from findback_backend.imaging.export import ThumbnailTooLargeError, export_jpeg
from findback_backend.imaging.redact import Box, RegionOutsideImageError, blur_regions
from findback_backend.policies.decision import DenyReason
from findback_backend.security.photo_tokens import (
    THUMBNAIL_PREFIX,
    InvalidPhotoTokenError,
    issue_approval_token,
    issue_check_token,
    open_check_token,
)
from findback_backend.security.tokens import TokenSigner
from findback_backend.services.errors import ServiceError
from findback_contracts.enums import PhotoCheckResult
from findback_contracts.errors import ErrorCode
from findback_contracts.photos import (
    PhotoCheckResponse,
    PhotoRedactRequest,
    PhotoRedactResponse,
    PhotoRegion,
    Region,
)

REVIEW_ADVICE: Final = (
    "The automatic privacy check is not available. Please review the photo and blur any "
    "faces, cards, or numbers manually."
)


def _refused(rule: str, code: ErrorCode) -> ServiceError:
    return ServiceError(DenyReason.INVALID_REQUEST, rule, code)


def _decoded(photo: bytes, rule: str) -> Image.Image:
    try:
        return decode_photo(photo)
    except InvalidImageError:
        raise _refused(rule, ErrorCode.INVALID_IMAGE) from None


def _boxes(regions: Sequence[PhotoRegion]) -> list[Box]:
    return [Box(r.x, r.y, r.width, r.height) for r in regions]


class PhotoService:
    def __init__(self, signer: TokenSigner) -> None:
        self._signer = signer

    def check(self, actor: Actor, photo: bytes) -> PhotoCheckResponse:
        """``POST /photos/check``."""
        image = _decoded(photo, "photos.check.valid_image")
        result = PhotoCheckResult.UNAVAILABLE
        return PhotoCheckResponse(
            result=result,
            check_token=issue_check_token(self._signer, actor.uid, photo, result),
            width=image.width,
            height=image.height,
            advice=REVIEW_ADVICE,
            suggested_regions=[Region(**box._asdict()) for box in suggest_regions(image)],
        )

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
