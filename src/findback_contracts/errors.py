"""Error response format and the error codes named by the architecture.

Every API error is ``{"code", "message", "requestId"}`` (architecture section 6).
Codes for generic HTTP failures are added with the API layer in Phase 5.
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


class ErrorResponse(ReadModel):
    """Error body. ``code`` is a plain string so a client can read codes it doesn't know yet."""

    code: str
    message: str
    request_id: str = ""
