"""``reports/{reportId}`` (original collection; create-only, never read by the app)."""

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import Report
from findback_backend.repositories.firestore_client import new_document_id
from findback_backend.repositories.mappers import report_to_doc

COLLECTION = "reports"


class ReportRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def new_id(self) -> str:
        """A fresh random document ID (call it outside transactions)."""
        return new_document_id()

    def create(self, transaction: Transaction, report: Report) -> None:
        transaction.create(
            self._client.collection(COLLECTION).document(report.id), report_to_doc(report)
        )
