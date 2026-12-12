"""Invalid IDs never reach Firestore: every ``get`` answers "missing" without a call."""

from typing import Any

import pytest

from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.claims import ClaimRepository
from findback_backend.repositories.idempotency import IdempotencyRepository, RecordLookup
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.secrets import SecretRepository

BAD_IDS = ["", "a/b", "../items", "/", ".", "..", "__name__", "x" * 1501]


class _NoCalls:
    """A client that fails the test if any document reference is built."""

    def __getattr__(self, name: str) -> Any:
        pytest.fail(f"the client was used ({name}) for an invalid ID")


@pytest.mark.parametrize("bad", BAD_IDS)
@pytest.mark.parametrize(
    "repository", [ItemRepository, SecretRepository, ClaimRepository, ChatRepository]
)
def test_get_with_invalid_id_is_missing(repository: Any, bad: str) -> None:
    assert repository(_NoCalls()).get(bad) is None


@pytest.mark.parametrize("bad", BAD_IDS)
def test_idempotency_get_with_invalid_id_is_missing(bad: str) -> None:
    lookup = IdempotencyRepository(_NoCalls()).get(object(), bad)  # type: ignore[arg-type]
    assert lookup == RecordLookup(exists=False, record=None)
