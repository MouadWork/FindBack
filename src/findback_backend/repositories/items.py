"""``items/{itemId}`` (original collection)."""

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import Item
from findback_backend.repositories.firestore_client import (
    is_valid_document_id,
    new_document_id,
)
from findback_backend.repositories.mappers import item_from_doc, item_to_doc
from findback_contracts.enums import ItemStatus, ItemType
from findback_contracts.limits import ITEMS_LIST_MAX

COLLECTION = "items"


class ItemRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _ref(self, item_id: str) -> DocumentReference:
        return self._client.collection(COLLECTION).document(item_id)

    def new_id(self) -> str:
        """A fresh random document ID (call it outside transactions)."""
        return new_document_id()

    def get(self, item_id: str, transaction: Transaction | None = None) -> Item | None:
        if not is_valid_document_id(item_id):
            return None
        snapshot = self._ref(item_id).get(transaction=transaction)
        return item_from_doc(snapshot.id, snapshot.to_dict()) if snapshot.exists else None

    def create(self, transaction: Transaction, item: Item) -> None:
        transaction.create(self._ref(item.id), item_to_doc(item))

    def replace(self, transaction: Transaction, item: Item) -> None:
        """Full replace, as the original ``updateItemPost`` (``batch.set``) for ``PUT``."""
        transaction.set(self._ref(item.id), item_to_doc(item))

    def set_status(
        self, transaction: Transaction, item_id: str, status: ItemStatus, updated_at: int
    ) -> None:
        """Partial update, as the original ``markItemReturnedAndCloseChat``."""
        transaction.update(self._ref(item_id), {"status": status.value, "updatedAt": updated_at})

    def delete(self, transaction: Transaction, item_id: str) -> None:
        transaction.delete(self._ref(item_id))

    def newest(self, limit: int = ITEMS_LIST_MAX) -> list[Item]:
        """The newest items first (original ``listRecentItems``, architecture C4)."""
        query = (
            self._client.collection(COLLECTION)
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        found = (item_from_doc(s.id, s.to_dict()) for s in query.stream())
        return [item for item in found if item is not None]

    def newest_active(self, item_type: ItemType, limit: int) -> list[Item]:
        """Active items of one type, newest first (original ``listOppositeActiveCandidates``)."""
        query = (
            self._client.collection(COLLECTION)
            .where(filter=firestore.FieldFilter("status", "==", ItemStatus.ACTIVE.value))
            .where(filter=firestore.FieldFilter("type", "==", item_type.value))
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        found = (item_from_doc(s.id, s.to_dict()) for s in query.stream())
        return [item for item in found if item is not None]

    def by_owner(self, owner_uid: str) -> list[Item]:
        """The owner's items, newest first (original ``listItemsByOwner``)."""
        query = (
            self._client.collection(COLLECTION)
            .where(filter=firestore.FieldFilter("ownerUid", "==", owner_uid))
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
        )
        found = (item_from_doc(s.id, s.to_dict()) for s in query.stream())
        return [item for item in found if item is not None]
