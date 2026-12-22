"""Suggest questions that help a finder verify a claimant. LOCAL_ONLY."""

from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_questions
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.common import DATA_RULE, TEXTS, ask, json_object
from findback_backend.ai.untrusted import bounded, untrusted_json
from findback_contracts.ai import OwnershipQuestionsResponse

MODE: Final = AIMode.LOCAL_ONLY
TITLE_MAX: Final = 120
DESCRIPTION_MAX: Final = 600  # as in the original

INSTRUCTIONS: Final = (
    "Suggest 2 or 3 short ownership verification questions that the finder of an item can "
    "ask a claimant, without giving away the answers. Return JSON only: "
    '{"questions": ["...", "..."]}.' + DATA_RULE
)
SCHEMA: Final = json_object(questions=TEXTS)
REQUIRED: Final = {"questions": list}


def _read(reply: AIReply, _fields: dict[str, Any]) -> OwnershipQuestionsResponse:
    return parse_questions(reply.text, reply.source, model=reply.model, latency_ms=reply.latency_ms)


def suggest_questions(ai: AIRouters, title: str, description: str) -> OwnershipQuestionsResponse:
    item = {
        "title": bounded(title, TITLE_MAX),
        "description": bounded(description, DESCRIPTION_MAX),
    }
    part = TextPart(untrusted_json("item", item), Sensitivity.PRIVATE)
    request = AIRequest("ownership_questions", INSTRUCTIONS, (part,), SCHEMA)
    return ask(ai.for_mode(MODE), request, REQUIRED, _read)
