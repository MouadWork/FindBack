"""Single use of logout tickets (architecture section 5.4, decision D8-1).

``consume`` records ``sha256(token ID)``, never the token ID or the ticket itself, with
the uid, the ticket's expiry (``expiresAt``, for a Firestore TTL policy) and the time
of use. It returns ``False`` if the ticket was already used.
"""

from datetime import UTC, datetime
from typing import Protocol

from google.cloud import firestore

from findback_backend.domain.clock import Clock
from findback_backend.repositories.auth_tickets import AuthTicketRepository
from findback_backend.security.hashing import sha256_hex


class TicketConsumer(Protocol):
    def consume(self, token_id: str, uid: str, expires_at: int) -> bool: ...


class AuthTicketService:
    def __init__(self, client: firestore.Client, clock: Clock) -> None:
        self._tickets = AuthTicketRepository(client)
        self._clock = clock

    def consume(self, token_id: str, uid: str, expires_at: int) -> bool:
        if not token_id:
            raise ValueError("a ticket has a token ID")
        doc = {
            "uid": uid,
            "expiresAt": datetime.fromtimestamp(expires_at, UTC),
            "consumedAt": datetime.fromtimestamp(self._clock.now_ms() / 1000, UTC),
        }
        return self._tickets.create_once(sha256_hex(token_id), doc)
