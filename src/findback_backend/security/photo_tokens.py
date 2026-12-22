"""Photo check and approval tokens (architecture section 8.4).

``POST /photos/check`` issues a **check token**: this user's original photo (by hash)
was checked, with this result. ``POST /photos/redact`` opens it and issues an
**approval token** for the exact thumbnail it exported. ``POST /items`` and
``PUT /items/{id}`` accept a thumbnail only with its approval token.

Both are ``TokenSigner`` tokens with their own purpose, so neither can stand in for the
other. They hold hashes only, never image data, and are stateless: an approval token
stays usable for its 30 minutes, by the same user and for the same thumbnail.
"""

import base64
import binascii
import hashlib
import hmac
from typing import Any, Final, TypeIs

from findback_backend.security.tokens import InvalidTokenError, TokenPurpose, TokenSigner
from findback_contracts.enums import PhotoCheckResult

CHECK_TOKEN_TTL_SECONDS: Final = 15 * 60
APPROVAL_TOKEN_TTL_SECONDS: Final = 30 * 60
# The redaction pipeline exports JPEG only, so nothing else can have been approved.
THUMBNAIL_PREFIX: Final = "data:image/jpeg;base64,"


class InvalidPhotoTokenError(Exception):
    """The token was refused. The message is a fixed label, safe to log."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _same(expected: str, actual: object) -> bool:
    """Constant-time comparison; anything but a string is refused."""
    return isinstance(actual, str) and hmac.compare_digest(
        expected.encode("utf-8"), actual.encode("utf-8")
    )


def _is_result(value: object) -> TypeIs[str]:
    return isinstance(value, str) and value in set(PhotoCheckResult)


def _open(
    signer: TokenSigner, token: object, purpose: TokenPurpose, fields: set[str]
) -> dict[str, Any]:
    try:
        data = signer.verify(token, purpose).data
    except InvalidTokenError as exc:
        raise InvalidPhotoTokenError(f"photo token {exc.reason}") from None
    if set(data) != fields:
        raise InvalidPhotoTokenError("photo token contents")
    return data


def issue_check_token(
    signer: TokenSigner, uid: str, original: bytes, result: PhotoCheckResult
) -> str:
    return signer.sign(
        TokenPurpose.PHOTO_CHECK,
        CHECK_TOKEN_TTL_SECONDS,
        {"uid": uid, "origSha256": _sha256(original), "result": result.value},
    )


def open_check_token(
    signer: TokenSigner, token: object, uid: str, original: bytes
) -> PhotoCheckResult:
    """The result recorded for exactly this user and this original photo."""
    data = _open(signer, token, TokenPurpose.PHOTO_CHECK, {"uid", "origSha256", "result"})
    if not _same(uid, data["uid"]):
        raise InvalidPhotoTokenError("photo token user")
    if not _same(_sha256(original), data["origSha256"]):
        raise InvalidPhotoTokenError("photo token image")
    if not _is_result(data["result"]):
        raise InvalidPhotoTokenError("photo token contents")
    return PhotoCheckResult(data["result"])


def issue_approval_token(
    signer: TokenSigner, uid: str, thumbnail: bytes, check_result: PhotoCheckResult
) -> str:
    """``thumbnail`` is the exported JPEG itself, not its data URL."""
    if check_result is PhotoCheckResult.ID_OR_CARD:
        raise ValueError("a photo of an ID or card is never approved")
    return signer.sign(
        TokenPurpose.PHOTO_APPROVAL,
        APPROVAL_TOKEN_TTL_SECONDS,
        {"uid": uid, "thumbSha256": _sha256(thumbnail), "checkResult": check_result.value},
    )


def _thumbnail_bytes(data_url: str) -> bytes:
    encoded = data_url.removeprefix(THUMBNAIL_PREFIX)
    if encoded == data_url:
        raise InvalidPhotoTokenError("thumbnail format")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidPhotoTokenError("thumbnail format") from None
    # One spelling per image: the stored text is exactly what the pipeline exported.
    if not raw or base64.b64encode(raw).decode("ascii") != encoded:
        raise InvalidPhotoTokenError("thumbnail format")
    return raw


def verify_approval(signer: TokenSigner, token: object, uid: str, thumbnail_data_url: str) -> bytes:
    """The thumbnail's JPEG, or ``InvalidPhotoTokenError`` unless ``uid`` may publish it."""
    data = _open(signer, token, TokenPurpose.PHOTO_APPROVAL, {"uid", "thumbSha256", "checkResult"})
    if not _same(uid, data["uid"]):
        raise InvalidPhotoTokenError("photo token user")
    thumbnail = _thumbnail_bytes(thumbnail_data_url)
    if not _same(_sha256(thumbnail), data["thumbSha256"]):
        raise InvalidPhotoTokenError("photo token image")
    if not _is_result(data["checkResult"]):
        raise InvalidPhotoTokenError("photo token contents")
    if data["checkResult"] == PhotoCheckResult.ID_OR_CARD:
        raise InvalidPhotoTokenError("photo token result")
    return thumbnail
