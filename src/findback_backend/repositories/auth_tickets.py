"""``authTickets/{sha256(tokenId)}``: used logout tickets (decision D8-1, P6-5).

One create-only write per use. Firestore refuses a second create of the same
document atomically, so a ticket can be used once even under concurrent requests.
The write is tried once with a bounded timeout (D8-7): an outage fails fast instead of
holding a worker thread through the SDK's retries.
"""

from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore

COLLECTION = "authTickets"
WRITE_TIMEOUT_SECONDS = 10.0


class AuthTicketRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def create_once(self, ticket_hash: str, doc: dict[str, Any]) -> bool:
        """``True`` if this call created the record; ``False`` if it already existed."""
        ref = self._client.collection(COLLECTION).document(ticket_hash)
        try:
            ref.create(doc, retry=None, timeout=WRITE_TIMEOUT_SECONDS)
        except AlreadyExists:
            return False
        return True
