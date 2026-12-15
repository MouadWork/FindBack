"""``chats/{claimId}/messages/{messageId}`` (original subcollection; never changed).

Messages are read in a stable order: ``createdAt``, then the document ID. A position in
that order is a ``MessageCursor``; it is written ``"<createdAt>:<messageId>"`` in the
API (``GET /chats/{id}/messages?after=...``). Because the document ID breaks ties,
messages that share a millisecond are never split or skipped at a page boundary.

Reads work on *examined* documents: every stored document the query returned,
readable or not. Unreadable documents are never returned as messages, but they do
move the cursor forward, so they cannot stall a reader. Only documents whose
``createdAt`` is a number from 0 to ``CREATED_AT_MAX`` are examined at all; anything
else (missing, null, text, negative, too large, NaN) cannot be a message and is
excluded by the query itself.
"""

import re
from dataclasses import dataclass
from typing import Any, Self, cast

from google.cloud import firestore
from google.cloud.firestore_v1.base_document import DocumentSnapshot
from google.cloud.firestore_v1.base_query import BaseQuery
from google.cloud.firestore_v1.collection import CollectionReference
from google.cloud.firestore_v1.field_path import FieldPath
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.models import ChatMessage
from findback_backend.repositories.chats import COLLECTION as CHATS
from findback_backend.repositories.firestore_client import (
    is_valid_document_id,
    new_document_id,
)
from findback_backend.repositories.mappers import message_from_doc, message_to_doc
from findback_contracts.limits import MESSAGES_PAGE_MAX

SUBCOLLECTION = "messages"

# Milliseconds since the epoch: no sign, no leading zeros, at most 16 digits.
_CURSOR = re.compile(r"(0|[1-9][0-9]{0,15}):(.+)")
CREATED_AT_MAX = 9_999_999_999_999_999

# How far a forward page may read past its limit to find a position it can name
# (see ``MessageRepository.page``).
POSITION_SEARCH_MAX = MESSAGES_PAGE_MAX


@dataclass(frozen=True)
class MessageCursor:
    """A position in the message order: just after the message it names."""

    created_at: int
    message_id: str

    def encode(self) -> str:
        return f"{self.created_at}:{self.message_id}"

    @classmethod
    def decode(cls, text: str) -> Self | None:
        """Parse ``"<createdAt>:<messageId>"``; None if it is not a valid cursor."""
        match = _CURSOR.fullmatch(text)
        if match is None or not is_valid_document_id(match.group(2)):
            return None
        return cls(int(match.group(1)), match.group(2))

    @classmethod
    def of(cls, message: ChatMessage) -> Self:
        return cls(message.created_at, message.id)

    def fields(self) -> dict[str, Any]:
        """The cursor values for a query ordered by ``createdAt``, then ``__name__``."""
        return {"createdAt": self.created_at, "__name__": self.message_id}


type Snapshot = DocumentSnapshot[Any]


def position_of(snapshot: Snapshot) -> MessageCursor | None:
    """The cursor just after a stored document, or None if no cursor can name it.

    Readable or not, a document can be named when its ``createdAt`` is a whole
    number (``3000`` or ``3000.0``) in range. A fractional ``createdAt`` (never
    written by this app) sits between two whole numbers and has no cursor.
    """
    data = snapshot.to_dict() or {}
    value = data.get("createdAt")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    whole = int(value)
    if not 0 <= whole <= CREATED_AT_MAX or not is_valid_document_id(snapshot.id):
        return None
    return MessageCursor(whole, snapshot.id)


@dataclass(frozen=True)
class MessagePage:
    """A forward page: readable messages, and where the next page starts."""

    messages: list[ChatMessage]
    next_cursor: MessageCursor | None


@dataclass(frozen=True)
class MessageOverlap:
    """The newest messages before a cursor; ``truncated`` if older ones were left out."""

    messages: list[ChatMessage]
    truncated: bool


def _readable(examined: list[Snapshot]) -> list[ChatMessage]:
    found = (message_from_doc(s.id, s.to_dict()) for s in examined)
    return [message for message in found if message is not None]


class MessageRepository:
    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def _collection(self, chat_id: str) -> CollectionReference:
        chat = self._client.collection(CHATS).document(chat_id)
        return cast("CollectionReference", chat.collection(SUBCOLLECTION))

    def _in_range(self, chat_id: str, lowest: int, direction: str) -> BaseQuery:
        query = (
            self._collection(chat_id)
            .where(filter=firestore.FieldFilter("createdAt", ">=", max(lowest, 0)))
            .where(filter=firestore.FieldFilter("createdAt", "<=", CREATED_AT_MAX))
            .order_by("createdAt", direction=direction)
            .order_by(FieldPath.document_id(), direction=direction)
        )
        return cast("BaseQuery", query)

    def _forward(self, chat_id: str) -> BaseQuery:
        return self._in_range(chat_id, 0, firestore.Query.ASCENDING)

    @staticmethod
    def _examine(query: Any, transaction: Transaction | None) -> list[Snapshot]:
        return list(query.stream(transaction=transaction))

    def new_id(self) -> str:
        """A fresh random message ID (call it outside transactions)."""
        return new_document_id()

    def create(self, transaction: Transaction, chat_id: str, message: ChatMessage) -> None:
        transaction.create(self._collection(chat_id).document(message.id), message_to_doc(message))

    def page(
        self,
        chat_id: str,
        after: MessageCursor | None = None,
        limit: int = MESSAGES_PAGE_MAX,
        transaction: Transaction | None = None,
    ) -> MessagePage:
        """Examine up to ``limit`` documents strictly after ``after``, oldest first.

        ``next_cursor`` names the last examined document that a cursor can name, so
        unreadable documents are passed over on the next page. If the last examined
        document cannot be named (fractional ``createdAt``), up to
        ``POSITION_SEARCH_MAX`` more documents are examined until one can be; since
        such documents are unreadable, at most ``limit`` messages are returned. When
        nothing is examined, ``next_cursor`` is ``after`` unchanged (None for an
        empty chat read from the start).

        The original read the first 200 messages oldest first. ``chat_id`` must
        already have been checked by the caller.
        """
        query = self._forward(chat_id)
        if after is not None:
            query = query.start_after(after.fields())
        examined = self._examine(query.limit(limit), transaction)
        if examined and position_of(examined[-1]) is None:
            more_query = self._forward(chat_id).start_after(examined[-1])
            more = self._examine(more_query.limit(POSITION_SEARCH_MAX), transaction)
            for snapshot in more:
                examined.append(snapshot)
                if position_of(snapshot) is not None:
                    break
        next_cursor = after
        for snapshot in reversed(examined):
            position = position_of(snapshot)
            if position is not None:
                next_cursor = position
                break
        return MessagePage(_readable(examined), next_cursor)

    def newest(self, chat_id: str, limit: int = MESSAGES_PAGE_MAX) -> list[ChatMessage]:
        """The readable messages among the newest ``limit`` documents, oldest first."""
        query = self._in_range(chat_id, 0, firestore.Query.DESCENDING).limit(limit)
        return _readable(self._examine(query, None)[::-1])

    def overlap(
        self,
        chat_id: str,
        cursor: MessageCursor,
        since_ms: int,
        cap: int,
        transaction: Transaction | None = None,
    ) -> MessageOverlap:
        """The newest documents with ``createdAt >= since_ms`` before ``cursor``, oldest first.

        Used for the re-poll overlap: it re-delivers recent messages, including any
        that committed late with an older ``createdAt`` than messages already seen.
        At most ``cap`` documents are examined, newest first, so the ones just behind
        the cursor (where late commits land) are always kept. If more than ``cap``
        exist, ``truncated`` is true: older messages in the window were not checked.
        Unreadable documents count toward ``cap``.
        """
        query = self._in_range(chat_id, since_ms, firestore.Query.DESCENDING)
        newest_first = self._examine(query.start_after(cursor.fields()).limit(cap + 1), transaction)
        kept = newest_first[:cap]
        return MessageOverlap(_readable(kept[::-1]), truncated=len(newest_first) > cap)
