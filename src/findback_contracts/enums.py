"""Enumerations shared by the frontend and backend.

Values are the exact strings stored in Firestore and used by the original FindBack.
"""

from enum import StrEnum


class ItemType(StrEnum):
    LOST = "lost"
    FOUND = "found"


class ItemStatus(StrEnum):
    ACTIVE = "active"
    RETURNED = "returned"


class ItemCategory(StrEnum):
    ELECTRONICS = "electronics"
    KEYS = "keys"
    BAGS = "bags"
    CLOTHING = "clothing"
    BOOKS = "books"
    ACCESSORIES = "accessories"
    SPORTS = "sports"
    OTHER = "other"


class ClaimStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ClaimDecision(StrEnum):
    """The two decisions a finder can make on a pending claim."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ClaimRole(StrEnum):
    """Which side of a claim the caller is listing (``GET /claims?role=``)."""

    FINDER = "finder"
    CLAIMANT = "claimant"


class ChatStatus(StrEnum):
    OPEN = "open"
    BLOCKED = "blocked"
    CLOSED = "closed"


class ReportTargetType(StrEnum):
    ITEM = "item"
    CHAT = "chat"


class MatchTier(StrEnum):
    STRONG = "strong"
    POSSIBLE = "possible"
    WEAK = "weak"


class RiskLevel(StrEnum):
    SAFE = "safe"
    WARNING = "warning"


class InferenceSource(StrEnum):
    """Where an AI result was produced (architecture section 8.2)."""

    LOCAL_SERVER = "LOCAL_SERVER"
    CLOUD_GEMINI = "CLOUD_GEMINI"


class PhotoCheckResult(StrEnum):
    """Outcome recorded in a photo check token (architecture section 8.4)."""

    OK = "ok"
    SENSITIVE = "sensitive"
    ID_OR_CARD = "id_or_card"
    UNAVAILABLE = "unavailable"


class NotificationType(StrEnum):
    """In-app notification types (architecture section 7.5)."""

    CLAIM_RECEIVED = "claim_received"
    CLAIM_ACCEPTED = "claim_accepted"
    CLAIM_REJECTED = "claim_rejected"
    NEW_MESSAGE = "new_message"
    CHAT_BLOCKED = "chat_blocked"
    ITEM_RETURNED = "item_returned"


class NotificationRefType(StrEnum):
    """Kind of document a notification points to."""

    CLAIM = "claim"
    CHAT = "chat"
