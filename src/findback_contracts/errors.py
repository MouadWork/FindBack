"""Error response format and the error codes named by the architecture.

Every API error is ``{"code", "message", "requestId"}`` (architecture section 6).
The generic codes at the end of ``ErrorCode`` were added with the API layer in
Phase 5 (decision P5-3); each one stands for one HTTP failure kind.
"""

from enum import StrEnum

from findback_contracts.common import ReadModel


class ErrorCode(StrEnum):
    RECENT_LOGIN_REQUIRED = "recent_login_required"
    ORIGIN_REJECTED = "origin_rejected"
    CONSENT_REQUIRED = "consent_required"
    MATCHING_UNAVAILABLE = "matching_unavailable"
    CLAIM_EXISTS = "claim_exists"
    IDEMPOTENCY_KEY_REQUIRED = "idempotency_key_required"
    IDEMPOTENCY_KEY_REUSED = "idempotency_key_reused"
    ID_OR_CARD_BLOCKED = "id_or_card_blocked"
    THUMBNAIL_TOO_LARGE = "thumbnail_too_large"
    THUMBNAIL_NOT_APPROVED = "thumbnail_not_approved"
    # Phase 7: an upload that is not a usable image; a refused photo check token.
    INVALID_IMAGE = "invalid_image"
    PHOTO_CHECK_INVALID = "photo_check_invalid"
    RATE_LIMITED = "rate_limited"  # Phase 8: too many AI requests
    # Generic codes (Phase 5).
    UNAUTHENTICATED = "unauthenticated"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    INVALID_STATE = "invalid_state"
    INVALID_REQUEST = "invalid_request"
    CONFLICT = "conflict"
    VALIDATION_FAILED = "validation_failed"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    CLIENT_HEADER_REQUIRED = "client_header_required"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"
    # Phase 6 (P6-8): Google sign-in is not configured here (dev has no OAuth client).
    OAUTH_UNAVAILABLE = "oauth_unavailable"
    INTERNAL_ERROR = "internal_error"


class ErrorResponse(ReadModel):
    """Error body. ``code`` is a plain string so a client can read codes it doesn't know yet."""

    code: str
    message: str
    request_id: str = ""
