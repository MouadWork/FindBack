"""Suggest a title, category, colour and description for an approved photo. PREFER_LOCAL.

Only the blurred thumbnail the user approved for publishing is sent, so it is ``PUBLIC``.
The caller must have verified its approval token.
"""

from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_item_description
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Sensitivity
from findback_backend.ai.tasks.common import IMAGE_RULE, TEXT, ask, json_object
from findback_contracts.ai import DescribePhotoResponse
from findback_contracts.enums import ItemCategory

MODE: Final = AIMode.PREFER_LOCAL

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


def describe_photo(ai: AIRouters, approved_jpeg: bytes) -> DescribePhotoResponse:
    request = AIRequest(
        "describe_photo", INSTRUCTIONS, (ImagePart(approved_jpeg, Sensitivity.PUBLIC),), SCHEMA
    )
    return ask(ai.for_mode(MODE), request, REQUIRED, _read)
