"""Suggest a title, category, colour and description for an approved photo.

Only the blurred thumbnail the user approved for publishing is sent, so it is ``PUBLIC``.
The caller must have verified its approval token. Without the user's consent for this one
request the server's own AI alone is asked (LOCAL_ONLY); with it, the cloud is tried if
the local AI cannot answer (PREFER_LOCAL). Owner decision Q7, option b.
"""

from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_item_description
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Sensitivity
from findback_backend.ai.tasks.common import IMAGE_RULE, TEXT, ask, json_object
from findback_contracts.ai import DescribePhotoResponse
from findback_contracts.enums import ItemCategory

MODE: Final = AIMode.LOCAL_ONLY
CONSENTED_MODE: Final = AIMode.PREFER_LOCAL

INSTRUCTIONS: Final = (
    "Look at this lost-and-found photo, which its owner approved for publishing. Return "
    "JSON only with: title (a short object name of 3 to 8 words), category (one of "
    + ", ".join(ItemCategory)
    + "), color (the main color), and description (1 or 2 concise sentences about visible "
    "traits, without guessing private information)." + IMAGE_RULE
)
SCHEMA: Final = json_object(
    title=TEXT,
    category={"type": "string", "enum": list(ItemCategory)},
    color=TEXT,
    description=TEXT,
)
REQUIRED: Final = {"title": str, "category": str, "color": str, "description": str}


def _read(reply: AIReply, _fields: dict[str, Any]) -> DescribePhotoResponse:
    return parse_item_description(
        reply.text, reply.source, model=reply.model, latency_ms=reply.latency_ms
    )


def describe_photo(
    ai: AIRouters, approved_jpeg: bytes, *, cloud_consent: bool = False
) -> DescribePhotoResponse:
    request = AIRequest(
        "describe_photo", INSTRUCTIONS, (ImagePart(approved_jpeg, Sensitivity.PUBLIC),), SCHEMA
    )
    mode = CONSENTED_MODE if cloud_consent else MODE
    return ask(ai.for_mode(mode), request, REQUIRED, _read)
