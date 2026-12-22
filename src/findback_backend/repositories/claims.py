"""``claims/{itemId}_{uid}`` (original collection; create-only, never deleted)."""

from google.cloud import firestore
from google.cloud.firestore_v1.document import DocumentReference
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import Claim
from findback_backend.repositories.firestore_client import is_valid_document_id
from findback_backend.repositories.mappers import claim_from_doc, claim_to_doc
from findback_contracts.enums import ClaimStatus

COLLECTION = "claims"


class ClaimRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _ref(self, claim_id: str) -> DocumentReference:
        return self._client.collection(COLLECTION).document(claim_id)

    def get(self, claim_id: str, transaction: Transaction | None = None) -> Claim | None:
        if not is_valid_document_id(claim_id):
            return None
        snapshot = self._ref(claim_id).get(transaction=transaction)
        return claim_from_doc(snapshot.id, snapshot.to_dict()) if snapshot.exists else None

    def create(self, transaction: Transaction, claim: Claim) -> None:
        transaction.create(self._ref(claim.id), claim_to_doc(claim))

    def set_status(
        self, transaction: Transaction, claim_id: str, status: ClaimStatus, updated_at: int
    ) -> None:
        """Partial update, as the original ``decideClaim`` (other fields are kept as stored)."""
        transaction.update(self._ref(claim_id), {"status": status.value, "updatedAt": updated_at})

    def _list(self, field: str, uid: str) -> list[Claim]:
        query = (
            self._client.collection(COLLECTION)
            .where(filter=firestore.FieldFilter(field, "==", uid))
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
        )
        found = (claim_from_doc(s.id, s.to_dict()) for s in query.stream())
        return [claim for claim in found if claim is not None]

    def by_finder(self, uid: str) -> list[Claim]:
        """Original ``listFinderClaims``."""
        return self._list("finderUid", uid)

    def by_claimant(self, uid: str) -> list[Claim]:
        """Original ``listClaimantClaims``."""
        return self._list("claimantUid", uid)
