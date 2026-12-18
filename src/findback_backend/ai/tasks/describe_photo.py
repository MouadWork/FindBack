"""Suggest a title, category, colour and description for an approved photo.

Only the blurred thumbnail the user approved for publishing is sent, so it is ``PUBLIC``.
The caller must have verified its approval token. Without the user's consent for this one
request the server's own AI alone is asked (LOCAL_ONLY); with it, the cloud is tried if
the local AI cannot answer (PREFER_LOCAL). Owner decision Q7, option b.

A suggestion becomes public post text, so it must describe the object, never a person.
Measured on 2026-12-18 (``docs/vision_evaluation.md``): ``qwen3-vl:2b-instruct`` named the
person in the title or description of all 3 labelled photos with people, and an explicit
rule in the prompt did not change that (and lowered category accuracy from 1.0 to 0.8).
So the server checks the answer instead: a title or description that contains one of
``PERSON_WORDS`` is dropped and listed in ``withheld_fields``. A word list can miss a
phrasing; the user still reviews every field before publishing.
"""

import re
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
PERSON_WORDS: Final = (
    "person", "persons", "people", "man", "men", "woman", "women", "boy", "boys", "girl",
    "girls", "child", "children", "kid", "kids", "hiker", "hikers", "someone", "face",
    "faces", "lady", "gentleman", "wearing", "wears", "he", "she", "his", "her",
)  # fmt: skip
_PERSON: Final = re.compile(r"\b(" + "|".join(PERSON_WORDS) + r")\b", re.IGNORECASE)


def mentions_people(text: str) -> bool:
    """Whether ``text`` contains a person word as a whole word, in any case."""
    return _PERSON.search(text) is not None


def without_people(suggestion: DescribePhotoResponse) -> DescribePhotoResponse:
    """The suggestion with any title or description that names a person left empty."""
    withheld = [
        name for name in ("title", "description") if mentions_people(getattr(suggestion, name))
    ]
    if not withheld:
        return suggestion
    return suggestion.model_copy(update=dict.fromkeys(withheld, "") | {"withheld_fields": withheld})


def _read(reply: AIReply, _fields: dict[str, Any]) -> DescribePhotoResponse:
    return without_people(
        parse_item_description(
            reply.text, reply.source, model=reply.model, latency_ms=reply.latency_ms
        )
    )


def describe_photo(
    ai: AIRouters, approved_jpeg: bytes, *, cloud_consent: bool = False
) -> DescribePhotoResponse:
    request = AIRequest(
        "describe_photo", INSTRUCTIONS, (ImagePart(approved_jpeg, Sensitivity.PUBLIC),), SCHEMA
    )
    mode = CONSENTED_MODE if cloud_consent else MODE
    return ask(ai.for_mode(mode), request, REQUIRED, _read)
