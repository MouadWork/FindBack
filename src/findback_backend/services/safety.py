"""Safety service: ownership questions and the chat scam check (architecture section 7.3).

Both use the server's own AI, or the cloud AI when the user consents for that request, and
fall back to fixed texts when no usable answer comes. The scam check also applies fixed
rules (``safety.scam_rules``) every time, so it works without any AI.
"""

from typing import Final

from google.cloud import firestore

from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.ownership_questions import suggest_questions
from findback_backend.ai.tasks.scam_check import check_messages
from findback_backend.domain.actor import Actor
from findback_backend.policies.messages import can_read_messages
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.messages import MessageRepository
from findback_backend.safety.scam_rules import scam_signals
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
from findback_contracts.enums import RiskLevel
from findback_contracts.limits import SCAM_CHECK_MESSAGES_MAX

SCAM_REASONS_MAX: Final = 6


class SafetyService:
    def __init__(self, client: firestore.Client, ai: AIRouters) -> None:
        self._ai = ai
        self._chats = ChatRepository(client)
        self._messages = MessageRepository(client)

    def ownership_questions(self, request: OwnershipQuestionsRequest) -> OwnershipQuestionsResponse:
        """``POST /ai/ownership-questions``. Uses only what the caller typed."""
        try:
            return suggest_questions(
                self._ai,
                request.title,
                request.description,
                cloud_consent=request.cloud_consent,
            )
        except AIUnavailableError:
            return OwnershipQuestionsResponse(questions=list(STATIC_QUESTION_TEMPLATES))

    def scam_check(
        self, actor: Actor | None, chat_id: str, *, cloud_consent: bool = False
    ) -> ScamCheckResponse:
        """``POST /chats/{id}/scam-check``: the other person's latest messages.

        A signal found by the fixed rules is always reported, whatever an AI answers (the
        messages may be written to mislead it). Without an AI answer and without a signal
        the result has no risk level, only a safety tip.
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
            checked = check_messages(self._ai, theirs, cloud_consent=cloud_consent)
        except AIUnavailableError:
            checked = not_checked
        signals = scam_signals(theirs)
        if not signals:
            return checked
        reasons = [*signals, *(reason for reason in checked.reasons if reason not in signals)]
        return checked.model_copy(
            update={
                "is_suspicious": True,
                "risk_level": RiskLevel.WARNING,
                "reasons": reasons[:SCAM_REASONS_MAX],
            }
        )
