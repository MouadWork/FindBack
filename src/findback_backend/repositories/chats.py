"""``chats/{claimId}`` (original collection; create-only, never deleted)."""

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import Chat
from findback_backend.repositories.firestore_client import is_valid_document_id
from findback_backend.repositories.mappers import chat_from_doc, chat_to_doc

COLLECTION = "chats"


class ChatRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _ref(self, chat_id: str) -> DocumentReference:
        return self._client.collection(COLLECTION).document(chat_id)

    def get(self, chat_id: str, transaction: Transaction | None = None) -> Chat | None:
        if not is_valid_document_id(chat_id):
            return None
        snapshot = self._ref(chat_id).get(transaction=transaction)
        return chat_from_doc(snapshot.id, snapshot.to_dict()) if snapshot.exists else None

    def create(self, transaction: Transaction, chat: Chat) -> None:
        transaction.create(self._ref(chat.id), chat_to_doc(chat))

    def update_state(self, transaction: Transaction, chat: Chat) -> None:
        """Partial update of ``status``, ``updatedAt`` and, when set, ``blockedBy``.

        As the original ``blockChat`` and ``markItemReturnedAndCloseChat``: the other
        fields are kept exactly as stored.
        """
        changes: dict[str, object] = {"status": chat.status.value, "updatedAt": chat.updated_at}
        if chat.blocked_by is not None:
            changes["blockedBy"] = chat.blocked_by
        transaction.update(self._ref(chat.id), changes)

    def by_participant(self, uid: str) -> list[Chat]:
        """Original ``listMyChats``: most recently updated first."""
        query = (
            self._client.collection(COLLECTION)
            .where(filter=firestore.FieldFilter("participants", "array_contains", uid))
            .order_by("updatedAt", direction=firestore.Query.DESCENDING)
        )
        found = (chat_from_doc(s.id, s.to_dict()) for s in query.stream())
        return [chat for chat in found if chat is not None]
