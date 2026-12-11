"""Chat contracts (architecture section 7.1, chats area). Chats are visible to participants only."""

from typing import Annotated

from pydantic import Field, StringConstraints

from findback_contracts import limits
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.enums import ChatStatus


class MessageCreateRequest(WriteModel):
    """``POST /chats/{id}/messages``."""

    text: Annotated[
        str, StringConstraints(min_length=limits.MESSAGE_MIN, max_length=limits.MESSAGE_MAX)
    ]


class MessageView(ReadModel):
    id: str
    sender_uid: str = ""
    text: str = ""
    created_at: int = 0


class MessageListResponse(ReadModel):
    messages: list[MessageView] = Field(default_factory=list)


class ChatView(ReadModel):
    id: str
    claim_id: str = ""
    item_id: str = ""
    item_title: str = ""
    participants: list[str] = Field(default_factory=list)
    finder_uid: str = ""
    claimant_uid: str = ""
    status: ChatStatus = ChatStatus.OPEN
    blocked_by: str | None = None
    created_at: int = 0
    updated_at: int = 0


class ChatListResponse(ReadModel):
    chats: list[ChatView] = Field(default_factory=list)
