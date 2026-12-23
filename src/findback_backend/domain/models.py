"""Stored documents as the backend works with them (architecture section 7.2).

These mirror the original ``src/types/models.ts`` documents plus the new
notification document. Python attribute names are snake_case; converting to and
from Firestore's camelCase field names is the job of the Phase 4 mappers.
Timestamps are integer milliseconds.
"""

from dataclasses import dataclass

from findback_contracts.detections import DetectionResult
from findback_contracts.enums import (
    ChatStatus,
    ClaimStatus,
    ItemCategory,
    ItemStatus,
    ItemType,
    NotificationRefType,
    NotificationType,
    ReportTargetType,
)
from findback_contracts.items import ChosenObjectView


@dataclass(frozen=True)
class Item:
    id: str
    owner_uid: str
    owner_name: str
    type: ItemType
    title: str
    category: ItemCategory
    color: str
    description: str
    campus_area: str
    date: str
    status: ItemStatus
    questions: tuple[str, ...]
    created_at: int
    updated_at: int
    thumbnail_data_url: str | None = None
    # The object on the photo the owner chose, and the server's detection of it (section 8.6).
    chosen_object: ChosenObjectView | None = None
    detection: DetectionResult | None = None


@dataclass(frozen=True)
class ItemSecret:
    item_id: str
    owner_uid: str
    expected_details: str
    updated_at: int


@dataclass(frozen=True)
class Claim:
    id: str
    item_id: str
    item_title: str
    claimant_uid: str
    claimant_name: str
    finder_uid: str
    answers: tuple[str, ...]
    status: ClaimStatus
    created_at: int
    updated_at: int


@dataclass(frozen=True)
class Chat:
    id: str
    claim_id: str
    item_id: str
    item_title: str
    participants: tuple[str, str]
    finder_uid: str
    claimant_uid: str
    status: ChatStatus
    created_at: int
    updated_at: int
    blocked_by: str | None = None


@dataclass(frozen=True)
class ChatMessage:
    id: str
    sender_uid: str
    text: str
    created_at: int


@dataclass(frozen=True)
class Report:
    id: str
    reporter_uid: str
    target_type: ReportTargetType
    target_id: str
    reason: str
    created_at: int


@dataclass(frozen=True)
class Notification:
    """In-app notification (section 7.5). Holds no private content by design."""

    id: str
    recipient_uid: str
    type: NotificationType
    ref_type: NotificationRefType
    ref_id: str
    item_title: str
    created_at: int
    updated_at: int
    read: bool = False
