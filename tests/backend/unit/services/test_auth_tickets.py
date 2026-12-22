"""Logout-ticket consumption (services/auth_tickets.py) without Firestore.

The create-only record and concurrent single use are proven on the emulator in
tests/backend/integration/test_logout_sessions.py.
"""

from typing import Any, cast

import pytest
from google.cloud import firestore

from findback_backend.services.auth_tickets import AuthTicketService
from tests.fakes.clock import FakeClock


class NoFirestore:
    def collection(self, name: str) -> Any:
        raise AssertionError(f"Firestore must not be reached: {name}")


def test_a_ticket_without_a_token_id_is_never_recorded() -> None:
    service = AuthTicketService(cast(firestore.Client, NoFirestore()), FakeClock())
    with pytest.raises(ValueError, match="token ID"):
        service.consume("", "u1", 1_800_000_060)
