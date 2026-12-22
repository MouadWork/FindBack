"""Message paging on the emulator (audit M3 and the pagination review).

* The compound cursor ``(createdAt, id)`` never splits or skips messages that share
  a millisecond.
* A compound cursor alone does NOT catch a message that commits late with an older
  ``createdAt`` than messages already delivered; that is shown below. The re-poll
  overlap does: it returns the newest ``MESSAGE_OVERLAP_MAX`` documents before the
  cursor, whatever page limit the client uses, and sets ``overlapTruncated`` when
  the window held more, so the client reloads instead of trusting it.
* ``nextCursor`` comes from the last document examined, readable or not, so
  unreadable documents never stall a reader.
* ``send`` refuses to start a commit more than ``SEND_COMMIT_WINDOW_MS`` after its
  timestamp, measured on a monotonic clock, with a deadline fixed before any retry.
"""

from typing import Any

import pytest
from google.api_core.exceptions import Aborted
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.actor import Actor
from findback_backend.domain.models import ChatMessage
from findback_backend.repositories.firestore_client import TransactionContentionError
from findback_backend.repositories.messages import MessageCursor, MessageRepository
from findback_backend.services.chats import (
    MESSAGE_OVERLAP_MAX,
    MESSAGE_REPOLL_OVERLAP_MS,
    SEND_COMMIT_WINDOW_MS,
    ChatService,
)
from findback_contracts.chats import MessageCreateRequest, MessageListResponse, MessageView
from tests.backend.integration._flows import CLAIMANT, FINDER, accepted_chat, key
from tests.backend.integration.conftest import Services
from tests.fakes.clock import FakeClock

pytestmark = pytest.mark.integration


class ContractClient:
    """A poller that follows the documented client contract.

    Sends ``nextCursor`` as ``after``, merges by message ID, and reloads the chat
    from the start when ``overlapTruncated`` is true.
    """

    def __init__(self, svc: Services, actor: Actor, chat_id: str, limit: int) -> None:
        self._svc, self._actor, self._chat_id, self._limit = svc, actor, chat_id, limit
        self.cursor: str | None = None
        self.held: dict[str, MessageView] = {}
        self.delivered: list[str] = []  # what the user was shown, in order
        self.received = 0  # messages in responses, duplicates included
        self.truncations = 0

    def request(self, after: str | None) -> MessageListResponse:
        return self._svc.chats.messages(self._actor, self._chat_id, after, self._limit)

    def _merge(self, page: MessageListResponse) -> list[MessageView]:
        self.received += len(page.messages)
        new = [m for m in page.messages if m.id not in self.held]
        for message in new:
            self.held[message.id] = message
            self.delivered.append(message.id)
        return new

    def poll(self) -> list[MessageView]:
        """One poll; returns only the messages that were new to this client."""
        page = self.request(self.cursor)
        new = self._merge(page)
        self.cursor = page.next_cursor
        if page.overlap_truncated:
            self.truncations += 1
            new += self.reload()
        return new

    def reload(self) -> list[MessageView]:
        """Read the chat again from the start, page by page, until nothing is left."""
        cursor: str | None = None
        new: list[MessageView] = []
        for _ in range(1000):
            page = self.request(cursor)
            new += self._merge(page)
            if page.next_cursor == cursor:  # nothing more was examined
                break
            cursor = page.next_cursor
        self.cursor = cursor
        return new

    def poll_until_quiet(self, max_polls: int = 600) -> None:
        for _ in range(max_polls):
            before = self.cursor
            if not self.poll() and self.cursor == before:
                return
        pytest.fail("polling did not settle")


def _send(chats: ChatService, actor: Actor, chat_id: str, text: str) -> str:
    return chats.send(actor, chat_id, MessageCreateRequest(text=text), key()).response.id


def _stored_ids(svc: Services, chat_id: str) -> list[str]:
    return [m.id for m in MessageRepository(svc.client).page(chat_id).messages]


def _put(svc: Services, chat_id: str, docs: list[tuple[str, dict[str, Any]]]) -> None:
    """Store message documents directly, as a late commit or damaged data would."""
    messages = svc.client.collection("chats").document(chat_id).collection("messages")
    for start in range(0, len(docs), 400):
        batch = svc.client.batch()
        for doc_id, data in docs[start : start + 400]:
            batch.set(messages.document(doc_id), data)
        batch.commit()


def _message(created_at: float, text: str = "hello") -> dict[str, Any]:
    return {"senderUid": FINDER.uid, "text": text, "createdAt": created_at}


def _cursor(created_at: int, doc_id: str) -> str:
    return MessageCursor(created_at, doc_id).encode()


# Ties -----------------------------------------------------------------------------


def test_same_millisecond_messages_page_without_gaps_or_repeats(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    svc.clock.advance(1000)  # every message below gets this same createdAt
    sent = {_send(svc.chats, CLAIMANT, chat_id, f"m{n}") for n in range(7)}
    repo = MessageRepository(svc.client)
    collected: list[str] = []
    cursor: MessageCursor | None = None
    for _ in range(10):
        page = repo.page(chat_id, cursor, limit=2)
        if page.next_cursor == cursor:
            break
        collected += [m.id for m in page.messages]
        cursor = page.next_cursor
    assert len(collected) == len(set(collected)) == 7
    assert set(collected) == sent
    assert collected == sorted(collected)  # ties are ordered by document ID


def test_contract_client_collects_tied_messages_with_small_pages(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    svc.clock.advance(1000)
    sent = {_send(svc.chats, FINDER, chat_id, f"m{n}") for n in range(7)}
    client = ContractClient(svc, CLAIMANT, chat_id, limit=2)
    client.poll_until_quiet()
    assert set(client.held) == sent
    assert len(client.delivered) == 7


# Late commits and the overlap -------------------------------------------------------


def test_late_commit_is_missed_by_cursor_alone_but_caught_by_overlap(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    svc.clock.advance(60_000)
    late_worker = ChatService(svc.client, FakeClock(svc.clock.now_ms()))  # its clock stays here
    svc.clock.advance(5_000)
    early = _send(svc.chats, FINDER, chat_id, "committed first, newer timestamp")
    client = ContractClient(svc, CLAIMANT, chat_id, limit=200)
    client.poll_until_quiet()
    assert set(client.held) == {early}
    seen = MessageCursor.decode(client.cursor or "")
    assert seen is not None
    # A send whose createdAt was taken 5 s earlier commits only now.
    late = _send(late_worker, CLAIMANT, chat_id, "committed late, older timestamp")
    strict = MessageRepository(svc.client).page(chat_id, seen)
    assert late not in [m.id for m in strict.messages]  # the compound cursor alone misses it
    assert [m.id for m in client.poll()] == [late]  # the overlap re-delivers it
    assert set(client.held) == {early, late}
    assert client.poll() == []  # de-duplication: nothing is delivered twice
    assert client.delivered == [early, late]


@pytest.mark.parametrize(
    ("limit", "window"),
    [(1, 5), (2, 5), (200, MESSAGE_OVERLAP_MAX + 1)],
)
def test_late_message_among_more_than_limit_overlap_messages(
    svc: Services, limit: int, window: int
) -> None:
    """Review bug: the overlap used the client's limit and kept the OLDEST messages."""
    _, chat_id = accepted_chat(svc)
    base = svc.clock.now_ms() + 1000
    docs = [(f"m{n:04d}", _message(base + n * 10, f"m{n}")) for n in range(window)]
    _put(svc, chat_id, docs)
    client = ContractClient(svc, CLAIMANT, chat_id, limit)
    client.poll_until_quiet()
    assert len(client.held) == window
    assert client.cursor == _cursor(base + (window - 1) * 10, f"m{window - 1:04d}")
    # Committed late, stamped just behind the newest message the client holds.
    _put(svc, chat_id, [("late", _message(base + (window - 1) * 10 - 5, "late"))])
    response = client.request(client.cursor)
    assert "late" in [m.id for m in response.messages]  # newest overlap documents kept
    assert response.overlap_truncated is (window > MESSAGE_OVERLAP_MAX)
    assert len(response.messages) <= MESSAGE_OVERLAP_MAX + limit
    client.poll()
    assert "late" in client.held
    assert len(client.delivered) == len(set(client.delivered)) == window + 1


@pytest.mark.parametrize(("before_cursor", "truncated"), [(200, False), (201, True)])
def test_overlap_truncation_flag_boundary(
    svc: Services, before_cursor: int, truncated: bool
) -> None:
    _, chat_id = accepted_chat(svc)
    base = svc.clock.now_ms() + 1000
    docs = [(f"m{n:04d}", _message(base + n)) for n in range(before_cursor + 1)]
    _put(svc, chat_id, docs)
    cursor = _cursor(base + before_cursor, f"m{before_cursor:04d}")
    response = svc.chats.messages(CLAIMANT, chat_id, after=cursor, limit=1)
    assert response.overlap_truncated is truncated
    ids = [m.id for m in response.messages]
    assert len(ids) == MESSAGE_OVERLAP_MAX  # the cap does not depend on limit=1
    newest = range(before_cursor - MESSAGE_OVERLAP_MAX, before_cursor)
    assert ids == [f"m{n:04d}" for n in newest]
    assert response.next_cursor == cursor  # nothing after the cursor


def test_truncated_overlap_is_signalled_and_reload_recovers(svc: Services) -> None:
    """A late message older than the newest MESSAGE_OVERLAP_MAX is not silently lost."""
    _, chat_id = accepted_chat(svc)
    base = svc.clock.now_ms() + 1000
    window = MESSAGE_OVERLAP_MAX + 50
    _put(svc, chat_id, [(f"m{n:04d}", _message(base + n * 10)) for n in range(window)])
    client = ContractClient(svc, CLAIMANT, chat_id, limit=200)
    client.poll_until_quiet()
    assert len(client.held) == window
    _put(svc, chat_id, [("late", _message(base + 5, "late"))])  # behind the newest 200
    response = client.request(client.cursor)
    assert response.overlap_truncated
    assert "late" not in [m.id for m in response.messages]
    truncations = client.truncations
    client.poll()  # the contract: a truncated overlap triggers a reload
    assert client.truncations == truncations + 1
    assert "late" in client.held
    assert len(client.delivered) == len(set(client.delivered)) == window + 1


def test_overlap_is_bounded(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    svc.clock.advance(1000)
    old = _send(svc.chats, FINDER, chat_id, "old")
    svc.clock.advance(MESSAGE_REPOLL_OVERLAP_MS + 1)
    recent = _send(svc.chats, FINDER, chat_id, "recent")
    svc.clock.advance(1000)
    newest = _send(svc.chats, FINDER, chat_id, "newest")
    stored = {m.id: m for m in MessageRepository(svc.client).page(chat_id).messages}
    cursor = MessageCursor.of(stored[newest]).encode()
    response = svc.chats.messages(CLAIMANT, chat_id, after=cursor)
    assert [m.id for m in response.messages] == [recent]  # within the overlap; "old" is not
    assert not response.overlap_truncated
    assert old in stored


def test_repeated_polling_shows_each_message_once(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    client = ContractClient(svc, CLAIMANT, chat_id, limit=2)
    sent: list[str] = []
    for burst in (3, 0, 2, 0, 1):
        for n in range(burst):
            svc.clock.advance(100)
            sent.append(_send(svc.chats, FINDER, chat_id, f"m{len(sent)}-{n}"))
        for _ in range(3):
            client.poll()
    client.poll_until_quiet()
    assert client.delivered == sent  # every message once, in order
    assert client.received > len(sent)  # responses did repeat messages (the overlap)


# Unreadable documents and nextCursor ----------------------------------------------


@pytest.mark.parametrize("limit", [1, 2])
def test_unreadable_documents_after_the_cursor_do_not_stall(svc: Services, limit: int) -> None:
    _, chat_id = accepted_chat(svc)
    t = svc.clock.now_ms() + 1000
    _put(svc, chat_id, [("a", _message(t, "A"))])
    client = ContractClient(svc, CLAIMANT, chat_id, limit)
    client.poll_until_quiet()
    assert client.cursor == _cursor(t, "a")
    unreadable: list[tuple[str, dict[str, Any]]] = [
        ("u1", {"createdAt": t + 1, "text": "no sender"}),
        ("u2", {"createdAt": t + 2, "senderUid": 7, "text": "number sender"}),
        ("u3", {"createdAt": float(t + 3), "senderUid": FINDER.uid, "text": "float time"}),
    ]
    _put(svc, chat_id, [*unreadable, ("b", _message(t + 4, "B"))])
    first = client.request(client.cursor)
    assert first.next_cursor == _cursor(t + limit, f"u{limit}")  # moved past unreadable ones
    assert all(m.id in {"a", "b"} for m in first.messages)  # contents never exposed
    client.poll_until_quiet()
    assert set(client.held) == {"a", "b"}
    assert client.cursor == _cursor(t + 4, "b")


def test_only_unreadable_documents_still_move_the_cursor(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    t = svc.clock.now_ms() + 1000
    _put(svc, chat_id, [(f"u{n}", {"createdAt": t + n, "text": "x"}) for n in range(3)])
    first = svc.chats.messages(CLAIMANT, chat_id, limit=2)
    assert first.messages == []
    assert first.next_cursor == _cursor(t + 1, "u1")
    second = svc.chats.messages(CLAIMANT, chat_id, after=first.next_cursor, limit=2)
    assert second.messages == []
    assert second.next_cursor == _cursor(t + 2, "u2")
    third = svc.chats.messages(CLAIMANT, chat_id, after=second.next_cursor, limit=2)
    assert third.messages == []
    assert third.next_cursor == second.next_cursor  # caught up


def test_fractional_timestamps_cannot_stall_the_cursor(svc: Services) -> None:
    """A fractional createdAt has no cursor; the page reads on to the next nameable one."""
    _, chat_id = accepted_chat(svc)
    t = svc.clock.now_ms() + 1000
    fractional = [("f", _message(t + 0.25, "F")), ("g", _message(t + 0.5, "G"))]
    _put(svc, chat_id, [("a", _message(t, "A")), *fractional])
    after_a = _cursor(t, "a")
    alone = svc.chats.messages(CLAIMANT, chat_id, after=after_a, limit=1)
    assert alone.messages == []
    assert alone.next_cursor == after_a  # "f" and "g" were examined but cannot be named
    _put(svc, chat_id, [("b", _message(t + 1, "B"))])
    page = svc.chats.messages(CLAIMANT, chat_id, after=after_a, limit=1)
    assert [m.id for m in page.messages] == ["b"]  # at most limit messages
    assert page.next_cursor == _cursor(t + 1, "b")


def test_cursor_when_nothing_is_found(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    empty = svc.chats.messages(CLAIMANT, chat_id)
    assert empty.messages == []
    assert empty.next_cursor is None  # nothing examined, nothing sent
    assert not empty.overlap_truncated
    echoed = svc.chats.messages(CLAIMANT, chat_id, after="123:abc")
    assert echoed.messages == []
    assert echoed.next_cursor == "123:abc"
    # Documents whose createdAt cannot be a message time are never examined.
    junk: list[tuple[str, dict[str, Any]]] = [
        ("missing", {"text": "x"}),
        ("null", {"createdAt": None}),
        ("text", {"createdAt": "1000"}),
        ("negative", {"createdAt": -5}),
        ("bool", {"createdAt": True}),
        ("huge", {"createdAt": 10**17}),
        ("nan", {"createdAt": float("nan")}),
    ]
    _put(svc, chat_id, junk)
    still = svc.chats.messages(CLAIMANT, chat_id, limit=1)
    assert still.messages == []
    assert still.next_cursor is None


# The send window (monotonic clock) -----------------------------------------------


class _ScriptedMonotonic:
    """Returns the given readings in turn, then keeps the last one."""

    def __init__(self, *readings: int) -> None:
        self._readings = list(readings)
        self.calls = 0

    def monotonic_ms(self) -> int:
        self.calls += 1
        return self._readings.pop(0) if len(self._readings) > 1 else self._readings[0]


class _OneReadingWallClock:
    """A wall clock that may be read once: a later jump could not affect send."""

    def __init__(self, now_ms: int) -> None:
        self._now_ms: int | None = now_ms

    def now_ms(self) -> int:
        if self._now_ms is None:
            raise AssertionError("send read the wall clock twice")
        now, self._now_ms = self._now_ms, None
        return now


def _service(svc: Services, *readings: int) -> ChatService:
    wall = _OneReadingWallClock(svc.clock.now_ms())
    return ChatService(svc.client, wall, _ScriptedMonotonic(*readings))


def test_send_refuses_to_commit_outside_its_window(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    slow = _service(svc, 5_000, 5_000 + SEND_COMMIT_WINDOW_MS + 1)
    k = key()
    request = MessageCreateRequest(text="too slow")
    with pytest.raises(TransactionContentionError):
        slow.send(CLAIMANT, chat_id, request, k)
    assert _stored_ids(svc, chat_id) == []  # nothing written, record not stored
    retried = svc.chats.send(CLAIMANT, chat_id, request, k)  # same key, in time
    assert not retried.replayed
    assert _stored_ids(svc, chat_id) == [retried.response.id]


def test_send_at_the_window_edge_commits(svc: Services) -> None:
    _, chat_id = accepted_chat(svc)
    edge = _service(svc, 5_000, 5_000 + SEND_COMMIT_WINDOW_MS)
    sent = _send(edge, CLAIMANT, chat_id, "just in time")
    assert _stored_ids(svc, chat_id) == [sent]


def _abort_first_commit(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """The SDK retries a transaction whose commit is aborted; force that once."""
    original = Transaction._commit
    aborted: list[bool] = []

    def abort_once(self: Transaction) -> list[Any]:
        if not aborted:
            aborted.append(True)
            self._rollback()
            raise Aborted("simulated commit conflict")  # type: ignore[no-untyped-call]
        return original(self)

    monkeypatch.setattr(Transaction, "_commit", abort_once)
    return aborted


def _record_creates(monkeypatch: pytest.MonkeyPatch) -> list[ChatMessage]:
    original = MessageRepository.create
    created: list[ChatMessage] = []

    def recording(
        self: MessageRepository, tx: Transaction, chat_id: str, message: ChatMessage
    ) -> None:
        created.append(message)
        original(self, tx, chat_id, message)

    monkeypatch.setattr(MessageRepository, "create", recording)
    return created


def test_sdk_retry_keeps_the_original_deadline(
    svc: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deadline 10 s after the first reading; the retry checks at 11 s and must stop."""
    _, chat_id = accepted_chat(svc)
    monotonic = _ScriptedMonotonic(0, 4_000, 11_000)
    chats = ChatService(svc.client, _OneReadingWallClock(svc.clock.now_ms()), monotonic)
    aborted = _abort_first_commit(monkeypatch)
    created = _record_creates(monkeypatch)
    with pytest.raises(TransactionContentionError):
        chats.send(CLAIMANT, chat_id, MessageCreateRequest(text="retried too late"), key())
    assert aborted == [True]
    assert monotonic.calls == 3  # one deadline, one check per attempt
    assert len(created) == 1  # only the first attempt reached the write
    assert _stored_ids(svc, chat_id) == []


def test_sdk_retry_within_the_deadline_writes_once(
    svc: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, chat_id = accepted_chat(svc)
    monotonic = _ScriptedMonotonic(0, 4_000, 9_000)
    now = svc.clock.now_ms()
    chats = ChatService(svc.client, _OneReadingWallClock(now), monotonic)
    aborted = _abort_first_commit(monkeypatch)
    created = _record_creates(monkeypatch)
    sent = chats.send(CLAIMANT, chat_id, MessageCreateRequest(text="retried in time"), key())
    assert aborted == [True]
    assert monotonic.calls == 3
    assert [(m.id, m.created_at) for m in created] == [(sent.response.id, now)] * 2
    assert _stored_ids(svc, chat_id) == [sent.response.id]
