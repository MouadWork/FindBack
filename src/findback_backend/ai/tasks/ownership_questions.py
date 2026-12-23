"""Suggest questions that help a finder verify a claimant.

LOCAL_ONLY unless the user consents for this one request. The text is the title and
description of a post that will be public; private details are never part of it.
"""

from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_questions
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.common import DATA_RULE, TEXTS, ask, json_object
from findback_backend.ai.untrusted import bounded, untrusted_json
from findback_contracts.ai import OwnershipQuestionsResponse

MODE: Final = AIMode.LOCAL_ONLY
CONSENTED_MODE: Final = AIMode.PREFER_LOCAL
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


def suggest_questions(
    ai: AIRouters, title: str, description: str, *, cloud_consent: bool = False
) -> OwnershipQuestionsResponse:
    item = {
        "title": bounded(title, TITLE_MAX),
        "description": bounded(description, DESCRIPTION_MAX),
    }
    sensitivity = Sensitivity.PUBLIC if cloud_consent else Sensitivity.PRIVATE
    part = TextPart(untrusted_json("item", item), sensitivity)
    request = AIRequest("ownership_questions", INSTRUCTIONS, (part,), SCHEMA)
    mode = CONSENTED_MODE if cloud_consent else MODE
    return ask(ai.for_mode(mode), request, REQUIRED, _read)
