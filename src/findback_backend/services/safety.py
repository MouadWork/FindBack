"""Safety service: ownership questions and the chat scam check (architecture section 7.3).

Both use local AI only and fall back to fixed texts when it gives no usable answer.
"""

from google.cloud import firestore

from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.ownership_questions import suggest_questions
from findback_backend.ai.tasks.scam_check import check_messages
from findback_backend.domain.actor import Actor
from findback_backend.policies.messages import can_read_messages
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.messages import MessageRepository
from findback_backend.safety.static_tips import (
    STATIC_CHAT_SAFETY_TIPS,
    STATIC_QUESTION_TEMPLATES,
)
from findback_backend.services.errors import check
from findback_contracts.ai import (
    OwnershipQuestionsRequest,
    OwnershipQuestionsResponse,
    ScamCheckResponse,
)
from findback_contracts.limits import SCAM_CHECK_MESSAGES_MAX


class SafetyService:
    def __init__(self, client: firestore.Client, ai: AIRouters) -> None:
        self._ai = ai
        self._chats = ChatRepository(client)
        self._messages = MessageRepository(client)

    def ownership_questions(self, request: OwnershipQuestionsRequest) -> OwnershipQuestionsResponse:
        """``POST /ai/ownership-questions``. Uses only what the caller typed."""
        try:
            return suggest_questions(self._ai, request.title, request.description)
        except AIUnavailableError:
            return OwnershipQuestionsResponse(questions=list(STATIC_QUESTION_TEMPLATES))

    def scam_check(self, actor: Actor | None, chat_id: str) -> ScamCheckResponse:
        """``POST /chats/{id}/scam-check``: the other person's latest messages.

        Without an AI answer (or without any such message) nothing was checked, so the
        result has no risk level, only a safety tip.
        """
        chat = self._chats.get(chat_id)
        check(can_read_messages(actor, chat))
        assert actor is not None  # noqa: S101 (narrowed by the policy)
        newest = self._messages.newest(chat_id)
        theirs = [m.text for m in newest if m.sender_uid != actor.uid][-SCAM_CHECK_MESSAGES_MAX:]
        not_checked = ScamCheckResponse(advice=STATIC_CHAT_SAFETY_TIPS[0])
        if not theirs:
            return not_checked
        try:
            return check_messages(self._ai, theirs)
        except AIUnavailableError:
            return not_checked
