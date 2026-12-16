"""In-app notifications (architecture section 7.5, D8).

Two parts:

* ``NotificationWriter``: used by the claim and chat services *inside* the transaction
  of the triggering event, so a notification exists exactly when its event committed.
  IDs are deterministic (table in section 7.5), so a repeated event never adds a copy.
* ``NotificationService``: the recipient's list, unread count and mark-as-read.

A notification holds only ``recipientUid, type, refType, refId, itemTitle, createdAt,
updatedAt, read``: never answers, secrets, message text or the other person's name.
"""

from dataclasses import replace

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock
from findback_backend.domain.models import Chat, Claim, Notification
from findback_backend.policies.notifications import (
    can_list_notifications,
    can_mark_notification_read,
)
from findback_backend.repositories.firestore_client import run_transaction
from findback_backend.repositories.notifications import NotificationRepository
from findback_backend.services.errors import check
from findback_contracts.enums import ClaimStatus, NotificationRefType, NotificationType
from findback_contracts.notifications import (
    NotificationListResponse,
    NotificationView,
    UnreadCountResponse,
)

# --- deterministic IDs (section 7.5) ---------------------------------------------------


def claim_received_id(claim_id: str) -> str:
    return f"claim_received__{claim_id}"


def claim_decided_id(claim_id: str) -> str:
    return f"claim_decided__{claim_id}"


def new_message_id(chat_id: str, recipient_uid: str) -> str:
    return f"new_message__{chat_id}__{recipient_uid}"


def chat_blocked_id(chat_id: str, recipient_uid: str) -> str:
    return f"chat_blocked__{chat_id}__{recipient_uid}"


def item_returned_id(chat_id: str) -> str:
    return f"item_returned__{chat_id}"


def other_participant(chat: Chat, uid: str) -> str:
    first, second = chat.participants
    return second if uid == first else first


def notification_view(notification: Notification) -> NotificationView:
    return NotificationView(
        id=notification.id,
        type=notification.type,
        ref_type=notification.ref_type,
        ref_id=notification.ref_id,
        item_title=notification.item_title,
        created_at=notification.created_at,
        updated_at=notification.updated_at,
        read=notification.read,
    )


# --- writes inside the triggering transaction ------------------------------------------


class NotificationWriter:
    """Writes for the other services' transactions. Reads only in ``message_state``."""

    def __init__(self, client: firestore.Client) -> None:
        self._repository = NotificationRepository(client)

    def _put(
        self,
        tx: Transaction,
        notification_id: str,
        recipient_uid: str,
        kind: NotificationType,
        ref: tuple[NotificationRefType, str],
        item_title: str,
        now: int,
    ) -> None:
        self._repository.put(
            tx,
            Notification(
                id=notification_id,
                recipient_uid=recipient_uid,
                type=kind,
                ref_type=ref[0],
                ref_id=ref[1],
                item_title=item_title,
                created_at=now,
                updated_at=now,
                read=False,
            ),
        )

    def claim_received(self, tx: Transaction, claim: Claim, now: int) -> None:
        """To the finder, when a claim on their item is created."""
        self._put(
            tx,
            claim_received_id(claim.id),
            claim.finder_uid,
            NotificationType.CLAIM_RECEIVED,
            (NotificationRefType.CLAIM, claim.id),
            claim.item_title,
            now,
        )

    def claim_decided(self, tx: Transaction, claim: Claim, now: int) -> None:
        """To the claimant, when the finder accepts or rejects their claim."""
        accepted = claim.status is ClaimStatus.ACCEPTED
        self._put(
            tx,
            claim_decided_id(claim.id),
            claim.claimant_uid,
            NotificationType.CLAIM_ACCEPTED if accepted else NotificationType.CLAIM_REJECTED,
            (NotificationRefType.CLAIM, claim.id),
            claim.item_title,
            now,
        )

    def message_state(self, tx: Transaction, chat: Chat, sender_uid: str) -> Notification | None:
        """The recipient's ``new_message`` document, read before any write (section 7.5)."""
        recipient = other_participant(chat, sender_uid)
        return self._repository.get(new_message_id(chat.id, recipient), tx)

    def new_message(
        self, tx: Transaction, chat: Chat, sender_uid: str, current: Notification | None, now: int
    ) -> None:
        """At most one unread ``new_message`` per chat and recipient.

        Missing or read: set it unread with new timestamps. Already unread: only
        ``updatedAt`` changes.
        """
        recipient = other_participant(chat, sender_uid)
        if current is not None and not current.read:
            self._repository.touch(tx, current.id, now)
            return
        self._put(
            tx,
            new_message_id(chat.id, recipient),
            recipient,
            NotificationType.NEW_MESSAGE,
            (NotificationRefType.CHAT, chat.id),
            chat.item_title,
            now,
        )

    def chat_blocked(self, tx: Transaction, chat: Chat, blocker_uid: str, now: int) -> None:
        recipient = other_participant(chat, blocker_uid)
        self._put(
            tx,
            chat_blocked_id(chat.id, recipient),
            recipient,
            NotificationType.CHAT_BLOCKED,
            (NotificationRefType.CHAT, chat.id),
            chat.item_title,
            now,
        )

    def item_returned(self, tx: Transaction, chat: Chat, now: int) -> None:
        """To the claimant, when the finder confirms the hand-over in the chat."""
        self._put(
            tx,
            item_returned_id(chat.id),
            chat.claimant_uid,
            NotificationType.ITEM_RETURNED,
            (NotificationRefType.CHAT, chat.id),
            chat.item_title,
            now,
        )


# --- the recipient's side --------------------------------------------------------------


class NotificationService:
    def __init__(self, client: firestore.Client, clock: Clock) -> None:
        self._client = client
        self._clock = clock
        self._notifications = NotificationRepository(client)

    def list(self, actor: Actor | None) -> NotificationListResponse:
        """``GET /notifications``: the newest first, own only."""
        check(can_list_notifications(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        found = self._notifications.by_recipient(actor.uid)
        return NotificationListResponse(notifications=[notification_view(n) for n in found])

    def unread_count(self, actor: Actor | None) -> UnreadCountResponse:
        check(can_list_notifications(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        return UnreadCountResponse(count=len(self._notifications.unread_ids(actor.uid)))

    def mark_read(self, actor: Actor | None, notification_id: str) -> NotificationView:
        """``POST /notifications/{id}/read``: recipient only (404 for anyone else)."""
        now = self._clock.now_ms()

        def work(tx: Transaction) -> NotificationView:
            current = self._notifications.get(notification_id, tx)
            check(can_mark_notification_read(actor, current))
            assert current is not None  # noqa: S101 (narrowed by the policy)
            if current.read:
                return notification_view(current)
            self._notifications.mark_read(tx, current.id, now)
            return notification_view(replace(current, read=True, updated_at=now))

        return run_transaction(self._client, work)

    def mark_all_read(self, actor: Actor | None) -> UnreadCountResponse:
        """``POST /notifications/read-all``. Each one is re-checked in its own transaction."""
        check(can_list_notifications(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        for notification_id in self._notifications.unread_ids(actor.uid):
            self.mark_read(actor, notification_id)
        return self.unread_count(actor)
