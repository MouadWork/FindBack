"""Conversion between Firestore documents and domain records (architecture section 7.2).

Field names are the original camelCase names; timestamps are integer milliseconds.

* Reading is lenient (C10): unknown fields are ignored, and a missing ``questions``
  or ``answers`` list reads as empty. A document whose required fields are missing,
  of the wrong type or outside the allowed values is *unreadable*: the reader
  returns ``None``. Lists skip such documents and single reads treat them as
  missing (decision P4-6).
* Writing is strict: exactly the original fields, and optional fields
  (``thumbnailDataUrl``, ``blockedBy``) are left out when empty, as the original
  client did.
"""

from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from findback_backend.domain.models import (
    Chat,
    ChatMessage,
    Claim,
    Item,
    ItemSecret,
    Notification,
    Report,
)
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

type Document = Mapping[str, Any]


class _UnreadableError(Exception):
    pass


def _str(data: Document, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise _UnreadableError(key)
    return value


def _optional_str(data: Document, key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _UnreadableError(key)
    return value


def _int(data: Document, key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _UnreadableError(key)
    return value


def _strings(data: Document, key: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _UnreadableError(key)
    return tuple(value)


def _enum[E: StrEnum](enum: type[E], data: Document, key: str) -> E:
    value = data.get(key)
    if not isinstance(value, str):
        raise _UnreadableError(key)
    try:
        return enum(value)
    except ValueError:
        raise _UnreadableError(key) from None


def _read[R](build: Callable[[Document], R], data: Document | None) -> R | None:
    if data is None:
        return None
    try:
        return build(data)
    except _UnreadableError:
        return None


# Items -------------------------------------------------------------------------


def _detection(data: Document) -> DetectionResult | None:
    """The stored detection, or ``None`` if absent or unreadable (the item stays usable)."""
    value = data.get("detection")
    if value is None:
        return None
    try:
        return DetectionResult.model_validate(value)
    except ValidationError:
        return None


def _chosen_object(data: Document) -> ChosenObjectView | None:
    """The stored choice, or ``None`` if absent or unreadable (the item stays usable)."""
    value = data.get("chosenObject")
    if value is None:
        return None
    try:
        return ChosenObjectView.model_validate(value)
    except ValidationError:
        return None


def item_from_doc(doc_id: str, data: Document | None) -> Item | None:
    def build(d: Document) -> Item:
        return Item(
            id=doc_id,
            owner_uid=_str(d, "ownerUid"),
            owner_name=_str(d, "ownerName"),
            type=_enum(ItemType, d, "type"),
            title=_str(d, "title"),
            category=_enum(ItemCategory, d, "category"),
            color=_str(d, "color"),
            description=_str(d, "description"),
            campus_area=_str(d, "campusArea"),
            date=_str(d, "date"),
            status=_enum(ItemStatus, d, "status"),
            questions=_strings(d, "questions"),
            created_at=_int(d, "createdAt"),
            updated_at=_int(d, "updatedAt"),
            thumbnail_data_url=_optional_str(d, "thumbnailDataUrl"),
            chosen_object=_chosen_object(d),
            detection=_detection(d),
        )

    return _read(build, data)


def item_to_doc(item: Item) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "ownerUid": item.owner_uid,
        "ownerName": item.owner_name,
        "type": item.type.value,
        "title": item.title,
        "category": item.category.value,
        "color": item.color,
        "description": item.description,
        "campusArea": item.campus_area,
        "date": item.date,
        "status": item.status.value,
        "questions": list(item.questions),
        "createdAt": item.created_at,
        "updatedAt": item.updated_at,
    }
    if item.thumbnail_data_url:
        doc["thumbnailDataUrl"] = item.thumbnail_data_url
    if item.chosen_object is not None:
        doc["chosenObject"] = item.chosen_object.model_dump(by_alias=True, mode="json")
    if item.detection is not None:
        doc["detection"] = item.detection.model_dump(by_alias=True, mode="json")
    return doc


# Item secrets ------------------------------------------------------------------


def secret_from_doc(data: Document | None) -> ItemSecret | None:
    def build(d: Document) -> ItemSecret:
        return ItemSecret(
            item_id=_str(d, "itemId"),
            owner_uid=_str(d, "ownerUid"),
            expected_details=_str(d, "expectedDetails"),
            updated_at=_int(d, "updatedAt"),
        )

    return _read(build, data)


def secret_to_doc(secret: ItemSecret) -> dict[str, Any]:
    return {
        "itemId": secret.item_id,
        "ownerUid": secret.owner_uid,
        "expectedDetails": secret.expected_details,
        "updatedAt": secret.updated_at,
    }


# Claims ------------------------------------------------------------------------


def claim_from_doc(doc_id: str, data: Document | None) -> Claim | None:
    def build(d: Document) -> Claim:
        return Claim(
            id=doc_id,
            item_id=_str(d, "itemId"),
            item_title=_str(d, "itemTitle"),
            claimant_uid=_str(d, "claimantUid"),
            claimant_name=_str(d, "claimantName"),
            finder_uid=_str(d, "finderUid"),
            answers=_strings(d, "answers"),
            status=_enum(ClaimStatus, d, "status"),
            created_at=_int(d, "createdAt"),
            updated_at=_int(d, "updatedAt"),
        )

    return _read(build, data)


def claim_to_doc(claim: Claim) -> dict[str, Any]:
    return {
        "itemId": claim.item_id,
        "itemTitle": claim.item_title,
        "claimantUid": claim.claimant_uid,
        "claimantName": claim.claimant_name,
        "finderUid": claim.finder_uid,
        "answers": list(claim.answers),
        "status": claim.status.value,
        "createdAt": claim.created_at,
        "updatedAt": claim.updated_at,
    }


# Chats -------------------------------------------------------------------------


def chat_from_doc(doc_id: str, data: Document | None) -> Chat | None:
    def build(d: Document) -> Chat:
        participants = _strings(d, "participants")
        if len(participants) != 2:
            raise _UnreadableError("participants")
        return Chat(
            id=doc_id,
            claim_id=_str(d, "claimId"),
            item_id=_str(d, "itemId"),
            item_title=_str(d, "itemTitle"),
            participants=(participants[0], participants[1]),
            finder_uid=_str(d, "finderUid"),
            claimant_uid=_str(d, "claimantUid"),
            status=_enum(ChatStatus, d, "status"),
            created_at=_int(d, "createdAt"),
            updated_at=_int(d, "updatedAt"),
            blocked_by=_optional_str(d, "blockedBy"),
        )

    return _read(build, data)


def chat_to_doc(chat: Chat) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "claimId": chat.claim_id,
        "itemId": chat.item_id,
        "itemTitle": chat.item_title,
        "participants": list(chat.participants),
        "finderUid": chat.finder_uid,
        "claimantUid": chat.claimant_uid,
        "status": chat.status.value,
        "createdAt": chat.created_at,
        "updatedAt": chat.updated_at,
    }
    if chat.blocked_by:
        doc["blockedBy"] = chat.blocked_by
    return doc


# Chat messages -----------------------------------------------------------------


def message_from_doc(doc_id: str, data: Document | None) -> ChatMessage | None:
    def build(d: Document) -> ChatMessage:
        return ChatMessage(
            id=doc_id,
            sender_uid=_str(d, "senderUid"),
            text=_str(d, "text"),
            created_at=_int(d, "createdAt"),
        )

    return _read(build, data)


def message_to_doc(message: ChatMessage) -> dict[str, Any]:
    return {"senderUid": message.sender_uid, "text": message.text, "createdAt": message.created_at}


# Reports (write-only) ----------------------------------------------------------


def report_to_doc(report: Report) -> dict[str, Any]:
    return {
        "reporterUid": report.reporter_uid,
        "targetType": report.target_type.value,
        "targetId": report.target_id,
        "reason": report.reason,
        "createdAt": report.created_at,
    }


def report_from_doc(doc_id: str, data: Document | None) -> Report | None:
    """For the reporter's own data export only (AD1): reports are otherwise never read."""

    def build(d: Document) -> Report:
        return Report(
            id=doc_id,
            reporter_uid=_str(d, "reporterUid"),
            target_type=_enum(ReportTargetType, d, "targetType"),
            target_id=_str(d, "targetId"),
            reason=_str(d, "reason"),
            created_at=_int(d, "createdAt"),
        )

    return _read(build, data)


# Notifications (architecture section 7.5) ---------------------------------------


def notification_to_doc(notification: Notification) -> dict[str, Any]:
    """Exactly the section 7.5 fields: never answers, secrets, message text or names."""
    return {
        "recipientUid": notification.recipient_uid,
        "type": notification.type.value,
        "refType": notification.ref_type.value,
        "refId": notification.ref_id,
        "itemTitle": notification.item_title,
        "createdAt": notification.created_at,
        "updatedAt": notification.updated_at,
        "read": notification.read,
    }


def notification_from_doc(doc_id: str, data: Document | None) -> Notification | None:
    def build(d: Document) -> Notification:
        read = d.get("read", False)
        if not isinstance(read, bool):
            raise _UnreadableError("read")
        title = d.get("itemTitle", "")
        return Notification(
            id=doc_id,
            recipient_uid=_str(d, "recipientUid"),
            type=_enum(NotificationType, d, "type"),
            ref_type=_enum(NotificationRefType, d, "refType"),
            ref_id=_str(d, "refId"),
            item_title=title if isinstance(title, str) else "",
            created_at=_int(d, "createdAt"),
            updated_at=_int(d, "updatedAt"),
            read=read,
        )

    return _read(build, data)
