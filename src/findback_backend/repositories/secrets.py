"""``itemSecrets/{itemId}`` (original collection; private to the item's owner)."""

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import ItemSecret
from findback_backend.repositories.firestore_client import is_valid_document_id
from findback_backend.repositories.mappers import secret_from_doc, secret_to_doc

COLLECTION = "itemSecrets"


class SecretRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _ref(self, item_id: str) -> DocumentReference:
        return self._client.collection(COLLECTION).document(item_id)

    def get(self, item_id: str, transaction: Transaction | None = None) -> ItemSecret | None:
        if not is_valid_document_id(item_id):
            return None
        snapshot = self._ref(item_id).get(transaction=transaction)
        if not snapshot.exists:
            return None
        secret = secret_from_doc(snapshot.to_dict())
        # A secret stored under another item's ID is unreadable.
        return secret if secret is not None and secret.item_id == item_id else None

    def put(self, transaction: Transaction, secret: ItemSecret) -> None:
        transaction.set(self._ref(secret.item_id), secret_to_doc(secret))

    def delete(self, transaction: Transaction, item_id: str) -> None:
        transaction.delete(self._ref(item_id))
