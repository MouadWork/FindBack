"""``notifications/{deterministicId}`` (new, architecture section 7.5, D8).

Only the server writes them, inside the transaction of the event that triggers them.
The IDs are fixed by the event, so a retried or repeated event rewrites the same
document instead of adding a copy.
"""

from typing import Final

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import Notification
from findback_backend.repositories.firestore_client import is_valid_document_id
from findback_backend.repositories.mappers import notification_from_doc, notification_to_doc

COLLECTION: Final = "notifications"
LIST_MAX: Final = 100  # newest first; older notifications are not listed


class NotificationRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _ref(self, notification_id: str) -> DocumentReference:
        return self._client.collection(COLLECTION).document(notification_id)

    def get(
        self, notification_id: str, transaction: Transaction | None = None
    ) -> Notification | None:
        if not is_valid_document_id(notification_id):
            return None
        snapshot = self._ref(notification_id).get(transaction=transaction)
        if not snapshot.exists:
            return None
        return notification_from_doc(snapshot.id, snapshot.to_dict())

    def put(self, transaction: Transaction, notification: Notification) -> None:
        """Write the whole document (create or replace)."""
        transaction.set(self._ref(notification.id), notification_to_doc(notification))

    def touch(self, transaction: Transaction, notification_id: str, updated_at: int) -> None:
        """An unread notification about a newer event: only ``updatedAt`` changes."""
        transaction.update(self._ref(notification_id), {"updatedAt": updated_at})

    def mark_read(self, transaction: Transaction, notification_id: str, updated_at: int) -> None:
        transaction.update(self._ref(notification_id), {"read": True, "updatedAt": updated_at})

    def _of(self, uid: str) -> firestore.Query:
        return self._client.collection(COLLECTION).where(
            filter=firestore.FieldFilter("recipientUid", "==", uid)
        )

    def by_recipient(self, uid: str) -> list[Notification]:
        query = self._of(uid).order_by("updatedAt", direction=firestore.Query.DESCENDING)
        found = (notification_from_doc(s.id, s.to_dict()) for s in query.limit(LIST_MAX).stream())
        return [notification for notification in found if notification is not None]

    def unread_ids(self, uid: str) -> list[str]:
        query = self._of(uid).where(filter=firestore.FieldFilter("read", "==", False))
        return [snapshot.id for snapshot in query.select([]).stream()]
