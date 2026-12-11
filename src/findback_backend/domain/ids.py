"""Deterministic document IDs.

* Claims: ``{itemId}_{uid}`` (original ``firestore.rules``), so a user can claim an
  item only once.
* Chats: the chat ID is its claim ID (original).
* Notifications: the IDs of architecture section 7.5, so a second unread copy of
  the same notification cannot exist.
"""

from findback_contracts.enums import NotificationType


def _part(name: str, value: str) -> str:
    # Firestore document IDs may not be empty or contain "/".
    if not value or "/" in value:
        raise ValueError(f"{name} must be a non-empty ID without '/'")
    return value


def claim_id(item_id: str, claimant_uid: str) -> str:
    return f"{_part('item_id', item_id)}_{_part('claimant_uid', claimant_uid)}"


def chat_id(claim_id_: str) -> str:
    return _part("claim_id", claim_id_)


def claim_notification_id(kind: NotificationType, claim_id_: str) -> str:
    """``claim_received__{claimId}``, or ``claim_decided__{claimId}`` for both decisions."""
    claim = _part("claim_id", claim_id_)
    if kind is NotificationType.CLAIM_RECEIVED:
        return f"claim_received__{claim}"
    if kind in {NotificationType.CLAIM_ACCEPTED, NotificationType.CLAIM_REJECTED}:
        return f"claim_decided__{claim}"
    raise ValueError(f"{kind} is not a claim notification")


def new_message_notification_id(chat_id_: str, recipient_uid: str) -> str:
    return f"new_message__{_part('chat_id', chat_id_)}__{_part('recipient_uid', recipient_uid)}"


def chat_blocked_notification_id(chat_id_: str, recipient_uid: str) -> str:
    return f"chat_blocked__{_part('chat_id', chat_id_)}__{_part('recipient_uid', recipient_uid)}"


def item_returned_notification_id(chat_id_: str) -> str:
    return f"item_returned__{_part('chat_id', chat_id_)}"
