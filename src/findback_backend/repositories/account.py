"""Whole-account reads and writes for export and deletion (amendment AD1).

The other repositories serve one screen each, and some of their lists are capped
(notifications: the newest 100). Export and deletion must see *every* document of a
user, so the queries here have no limit. The writes go through ``BatchWriter``:
Firestore commits at most 500 writes at once, so the deletion is a series of batches,
not one transaction. Every step can be repeated, so an interrupted deletion is
finished by running it again.
"""

from typing import Any, Final, Self

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference

from findback_backend.domain.models import ChatMessage, Notification, Report
from findback_backend.repositories.chats import COLLECTION as CHATS
from findback_backend.repositories.claims import COLLECTION as CLAIMS
from findback_backend.repositories.idempotency import COLLECTION as IDEMPOTENCY
from findback_backend.repositories.items import COLLECTION as ITEMS
from findback_backend.repositories.mappers import (
    message_from_doc,
    notification_from_doc,
    report_from_doc,
)
from findback_backend.repositories.messages import SUBCOLLECTION as MESSAGES
from findback_backend.repositories.notifications import COLLECTION as NOTIFICATIONS
from findback_backend.repositories.reports import COLLECTION as REPORTS
from findback_backend.repositories.secrets import COLLECTION as SECRETS

BATCH_MAX: Final = 400  # below Firestore's 500 writes per commit


class BatchWriter:
    """Updates and deletes, committed every ``BATCH_MAX`` writes and at the end."""

    def __init__(self, client: firestore.Client) -> None:
        self._client = client
        self._batch = client.batch()
        self._pending = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if exc_type is None:
            self.flush()

    def _added(self) -> None:
        self._pending += 1
        if self._pending >= BATCH_MAX:
            self.flush()

    def update(self, ref: DocumentReference, changes: dict[str, Any]) -> None:
        self._batch.update(ref, changes)
        self._added()

    def delete(self, ref: DocumentReference) -> None:
        self._batch.delete(ref)
        self._added()

    def flush(self) -> None:
        if self._pending:
            self._batch.commit()
            self._batch = self._client.batch()
            self._pending = 0


class AccountRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def writer(self) -> BatchWriter:
        return BatchWriter(self._client)

    def item_ref(self, item_id: str) -> DocumentReference:
        return self._client.collection(ITEMS).document(item_id)

    def secret_ref(self, item_id: str) -> DocumentReference:
        return self._client.collection(SECRETS).document(item_id)

    def claim_ref(self, claim_id: str) -> DocumentReference:
        return self._client.collection(CLAIMS).document(claim_id)

    def chat_ref(self, chat_id: str) -> DocumentReference:
        return self._client.collection(CHATS).document(chat_id)

    def message_ref(self, chat_id: str, message_id: str) -> DocumentReference:
        messages = self.chat_ref(chat_id).collection(MESSAGES)
        return messages.document(message_id)  # type: ignore[no-any-return]

    def notification_ref(self, notification_id: str) -> DocumentReference:
        return self._client.collection(NOTIFICATIONS).document(notification_id)

    def report_ref(self, report_id: str) -> DocumentReference:
        return self._client.collection(REPORTS).document(report_id)

    def _where(self, collection: str, field: str, uid: str) -> firestore.Query:
        return self._client.collection(collection).where(
            filter=firestore.FieldFilter(field, "==", uid)
        )

    def messages_sent(self, chat_id: str, uid: str) -> list[ChatMessage]:
        """Every readable message ``uid`` sent in the chat, oldest first."""
        query = (
            self.chat_ref(chat_id)
            .collection(MESSAGES)
            .where(filter=firestore.FieldFilter("senderUid", "==", uid))
        )
        found = (message_from_doc(s.id, s.to_dict()) for s in query.stream())
        return sorted(
            (message for message in found if message is not None),
            key=lambda message: (message.created_at, message.id),
        )

    def message_ids_sent(self, chat_id: str, uid: str) -> list[str]:
        """Every message ``uid`` sent, readable or not (deletion must miss none)."""
        query = (
            self.chat_ref(chat_id)
            .collection(MESSAGES)
            .where(filter=firestore.FieldFilter("senderUid", "==", uid))
        )
        return [snapshot.id for snapshot in query.select([]).stream()]

    def notifications(self, uid: str) -> list[Notification]:
        found = (
            notification_from_doc(s.id, s.to_dict())
            for s in self._where(NOTIFICATIONS, "recipientUid", uid).stream()
        )
        listed = [notification for notification in found if notification is not None]
        return sorted(listed, key=lambda n: (-n.updated_at, n.id))

    def notification_ids(self, uid: str) -> list[str]:
        query = self._where(NOTIFICATIONS, "recipientUid", uid)
        return [snapshot.id for snapshot in query.select([]).stream()]

    def reports_filed(self, uid: str) -> list[Report]:
        found = (
            report_from_doc(s.id, s.to_dict())
            for s in self._where(REPORTS, "reporterUid", uid).stream()
        )
        listed = [report for report in found if report is not None]
        return sorted(listed, key=lambda report: (report.created_at, report.id))

    def report_ids(self, uid: str) -> list[str]:
        query = self._where(REPORTS, "reporterUid", uid)
        return [snapshot.id for snapshot in query.select([]).stream()]

    def idempotency_refs(self, uid: str) -> list[DocumentReference]:
        """Saved replies to the user's own requests; they can hold the user's data."""
        query = self._where(IDEMPOTENCY, "uid", uid)
        return [snapshot.reference for snapshot in query.select([]).stream()]
