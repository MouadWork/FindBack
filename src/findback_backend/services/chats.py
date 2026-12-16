"""Chat service (architecture section 7.3): list, view, messages, block, return.

Ports the original ``listMyChats``, the message subscription (now a page read),
``sendChatMessage``, ``blockChat`` and ``markItemReturnedAndCloseChat``. As in the
original, sending a message does not change the chat document. Each write also
writes its notification in the same transaction (section 7.5).
"""

from dataclasses import replace

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock, MonotonicClock, SystemMonotonicClock
from findback_backend.domain.models import Chat, ChatMessage
from findback_backend.policies.chats import (
    ItemReturnStep,
    can_list_chats,
    can_update_chat,
    can_view_chat,
    item_return_step,
)
from findback_backend.policies.decision import DenyReason
from findback_backend.policies.items import can_update_item
from findback_backend.policies.messages import can_read_messages, can_send_message
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.firestore_client import (
    TransactionContentionError,
    run_transaction,
)
from findback_backend.repositories.idempotency import IdempotencyRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.messages import (
    MessageCursor,
    MessageOverlap,
    MessagePage,
    MessageRepository,
)
from findback_backend.services import idempotency
from findback_backend.services.errors import ServiceError, check, deny
from findback_backend.services.idempotency import IdempotencyService, Idempotent
from findback_backend.services.notifications import NotificationWriter
from findback_contracts.chats import (
    ChatListResponse,
    ChatView,
    MessageCreateRequest,
    MessageListResponse,
    MessageView,
)
from findback_contracts.enums import ChatStatus, ItemStatus
from findback_contracts.limits import MESSAGES_PAGE_MAX

OPERATION_SEND = "chats.messages.create"
OPERATION_BLOCK = "chats.block"
OPERATION_RETURN = "chats.return"

# A send may start its commit at most this long after its createdAt was taken,
# measured on a monotonic clock (see send).
SEND_COMMIT_WINDOW_MS = 10_000
# Every cursor poll re-delivers this much history before the cursor. The 20 s above
# the commit window must cover the commit call itself and clock differences between
# backend workers; neither is enforced (known_issues.md).
MESSAGE_REPOLL_OVERLAP_MS = 30_000
# The overlap returns at most this many documents, the newest ones, whatever page
# limit the client asked for. If the window holds more, overlapTruncated is set.
MESSAGE_OVERLAP_MAX = MESSAGES_PAGE_MAX


def chat_view(chat: Chat) -> ChatView:
    return ChatView(
        id=chat.id,
        claim_id=chat.claim_id,
        item_id=chat.item_id,
        item_title=chat.item_title,
        participants=list(chat.participants),
        finder_uid=chat.finder_uid,
        claimant_uid=chat.claimant_uid,
        status=chat.status,
        blocked_by=chat.blocked_by,
        created_at=chat.created_at,
        updated_at=chat.updated_at,
    )


def message_view(message: ChatMessage) -> MessageView:
    return MessageView(
        id=message.id,
        sender_uid=message.sender_uid,
        text=message.text,
        created_at=message.created_at,
    )


class ChatService:
    def __init__(
        self,
        client: firestore.Client,
        clock: Clock,
        monotonic: MonotonicClock | None = None,
    ) -> None:
        self._client = client
        self._clock = clock
        self._monotonic = monotonic if monotonic is not None else SystemMonotonicClock()
        self._chats = ChatRepository(client)
        self._items = ItemRepository(client)
        self._messages = MessageRepository(client)
        self._idempotency = IdempotencyService(IdempotencyRepository(client))
        self._notify = NotificationWriter(client)

    def list(self, actor: Actor | None) -> ChatListResponse:
        check(can_list_chats(actor))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        return ChatListResponse(chats=[chat_view(c) for c in self._chats.by_participant(actor.uid)])

    def get(self, actor: Actor | None, chat_id: str) -> ChatView:
        chat = self._chats.get(chat_id)
        check(can_view_chat(actor, chat))
        assert chat is not None  # noqa: S101 (narrowed by the policy)
        return chat_view(chat)

    def messages(
        self,
        actor: Actor | None,
        chat_id: str,
        after: str | None = None,
        limit: int = MESSAGES_PAGE_MAX,
    ) -> MessageListResponse:
        """``GET /chats/{id}/messages?after&limit``, oldest first.

        Without ``after``: the messages among the first ``limit`` message documents
        (original behaviour). With ``after`` (a cursor ``"<createdAt>:<messageId>"``):
        the re-poll overlap, then the messages among the next ``limit`` documents.
        The overlap is the newest ``MESSAGE_OVERLAP_MAX`` documents from the
        ``MESSAGE_REPOLL_OVERLAP_MS`` before the cursor; ``overlap_truncated`` says
        older documents in that window were left out. Both parts are read from one
        consistent snapshot (a read-only transaction).

        Client contract: merge by message ID and drop duplicates; send
        ``next_cursor`` as ``after`` on the next poll; reload the chat from the start
        when ``overlap_truncated`` is true. The overlap re-delivers any message that
        committed late with an older timestamp; ``send`` refuses to start a commit
        more than ``SEND_COMMIT_WINDOW_MS`` after its timestamp.
        """
        chat = self._chats.get(chat_id)
        check(can_read_messages(actor, chat))
        if not 1 <= limit <= MESSAGES_PAGE_MAX:
            raise ServiceError(DenyReason.INVALID_REQUEST, "messages.read.page_bounds")
        cursor = None
        if after is not None:
            cursor = MessageCursor.decode(after)
            if cursor is None:
                raise ServiceError(DenyReason.INVALID_REQUEST, "messages.read.cursor")

        def read(tx: Transaction) -> tuple[MessageOverlap | None, MessagePage]:
            overlap = None
            if cursor is not None:
                since = cursor.created_at - MESSAGE_REPOLL_OVERLAP_MS
                overlap = self._messages.overlap(chat_id, cursor, since, MESSAGE_OVERLAP_MAX, tx)
            return overlap, self._messages.page(chat_id, cursor, limit, tx)

        overlap, page = run_transaction(self._client, read, read_only=True)
        found = (overlap.messages if overlap is not None else []) + page.messages
        return MessageListResponse(
            messages=[message_view(m) for m in found],
            next_cursor=page.next_cursor.encode() if page.next_cursor is not None else None,
            overlap_truncated=overlap is not None and overlap.truncated,
        )

    def send(
        self,
        actor: Actor,
        chat_id: str,
        request: MessageCreateRequest,
        idempotency_key: str | None,
    ) -> Idempotent[MessageView]:
        """``POST /chats/{id}/messages``.

        ``createdAt`` (wall clock), the message ID and the commit deadline (monotonic
        clock) are fixed once, before the transaction, so SDK retries reuse them and
        never extend the deadline.
        """
        scope = idempotency.scope(
            actor, OPERATION_SEND, idempotency_key, request, {"chatId": chat_id}
        )
        now = self._clock.now_ms()
        deadline = self._monotonic.monotonic_ms() + SEND_COMMIT_WINDOW_MS
        message = ChatMessage(self._messages.new_id(), actor.uid, request.text, now)

        def work(tx: Transaction) -> Idempotent[MessageView]:
            started = self._idempotency.begin(tx, scope, now, MessageView)
            if isinstance(started, Idempotent):
                return started
            chat = self._chats.get(chat_id, tx)
            check(can_send_message(actor, chat, message))
            assert chat is not None  # noqa: S101 (narrowed by the policy)
            notice = self._notify.message_state(tx, chat, actor.uid)  # read before writes
            if self._monotonic.monotonic_ms() > deadline:
                # Too late to commit with this createdAt: pollers may be past it.
                # Nothing is written; the client retries with the same key.
                raise TransactionContentionError("message send exceeded its commit window")
            self._messages.create(tx, chat_id, message)
            self._notify.new_message(tx, chat, actor.uid, notice, now)
            result = Idempotent(message_view(message), status_code=201)
            return self._idempotency.finish(tx, started, now, result, message.id)

        return run_transaction(self._client, work)

    def block(
        self, actor: Actor, chat_id: str, idempotency_key: str | None
    ) -> Idempotent[ChatView]:
        """``POST /chats/{id}/block``: any participant, open chats only."""
        scope = idempotency.scope(
            actor, OPERATION_BLOCK, idempotency_key, None, {"chatId": chat_id}
        )
        now = self._clock.now_ms()

        def work(tx: Transaction) -> Idempotent[ChatView]:
            started = self._idempotency.begin(tx, scope, now, ChatView)
            if isinstance(started, Idempotent):
                return started
            current = self._chats.get(chat_id, tx)
            proposed = replace(
                current if current is not None else _missing(chat_id),
                status=ChatStatus.BLOCKED,
                blocked_by=actor.uid,
                updated_at=now,
            )
            check(can_update_chat(actor, current, proposed))
            self._chats.update_state(tx, proposed)
            self._notify.chat_blocked(tx, proposed, actor.uid, now)
            result = Idempotent(chat_view(proposed), status_code=200)
            return self._idempotency.finish(tx, started, now, result, chat_id)

        return run_transaction(self._client, work)

    def mark_returned(
        self, actor: Actor, chat_id: str, idempotency_key: str | None
    ) -> Idempotent[ChatView]:
        """``POST /chats/{id}/return``: close the chat and, if still active, mark the item returned.

        The chat update is checked first (finder only, open chat; audit note S6), then
        the item step, whose write must also pass the item update policy. A deleted
        item is skipped (D4).
        """
        scope = idempotency.scope(
            actor, OPERATION_RETURN, idempotency_key, None, {"chatId": chat_id}
        )
        now = self._clock.now_ms()

        def work(tx: Transaction) -> Idempotent[ChatView]:
            started = self._idempotency.begin(tx, scope, now, ChatView)
            if isinstance(started, Idempotent):
                return started
            current = self._chats.get(chat_id, tx)
            item = self._items.get(current.item_id, tx) if current is not None else None
            closed = replace(
                current if current is not None else _missing(chat_id),
                status=ChatStatus.CLOSED,
                updated_at=now,
            )
            check(can_update_chat(actor, current, closed))
            step = item_return_step(actor, closed, item)
            if not isinstance(step, ItemReturnStep):
                deny(step)
            returned = None
            if step is ItemReturnStep.MARK_RETURNED:
                assert item is not None  # noqa: S101 (MARK_RETURNED needs an item)
                returned = replace(item, status=ItemStatus.RETURNED, updated_at=now)
                check(can_update_item(actor, item, returned))
            self._chats.update_state(tx, closed)
            if returned is not None:
                self._items.set_status(tx, returned.id, returned.status, now)
            self._notify.item_returned(tx, closed, now)
            result = Idempotent(chat_view(closed), status_code=200)
            return self._idempotency.finish(tx, started, now, result, chat_id)

        return run_transaction(self._client, work)


def _missing(chat_id: str) -> Chat:
    """A stand-in, used only so the policy can report a missing chat."""
    return Chat(chat_id, "", "", "", ("", ""), "", "", ChatStatus.OPEN, 0, 0)
