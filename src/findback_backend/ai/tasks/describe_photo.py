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

CATEGORY_GUIDE: Final = (
    "Categories: electronics = phones, laptops, tablets, earbuds, headphones, chargers, "
    "cables, cameras, calculators; keys = keys, key rings, car fobs, access badges; "
    "bags = backpacks, handbags, suitcases, pouches, wallets; clothing = jackets, coats, "
    "sweaters, hats, scarves, gloves, shoes; books = books, notebooks, folders, papers; "
    "accessories = glasses, watches, jewellery, umbrellas, bottles, mugs, ties; "
    "sports = balls, rackets, skateboards, sports gear; other = anything else. Pick "
    "electronics only for a device that is clearly electronic. If unsure, pick other."
)
INSTRUCTIONS: Final = (
    "Look at this lost-and-found photo, which its owner approved for publishing. Name the "
    "main object and return JSON only with: title (a short, specific object name of 3 to 8 "
    "words, for example 'Blue canvas backpack', not 'Item'), category (one of "
    + ", ".join(ItemCategory)
    + "), color (the main color of the object), and description (1 or 2 concise sentences "
    "about visible traits only: material, shape, brand or text if readable, marks, damage, "
    "attachments), brand (only a brand or name printed on the object and clearly readable, "
    "otherwise an empty string; never guess a brand, model, serial number or specification "
    "from the shape), and confidence ('high' if the object is clearly visible and you are "
    "sure what it is, 'low' if it is blurred, tiny, cut off or unclear, else 'medium'). "
    "Describe only what is visible; do not guess anything else, and leave a field empty "
    "rather than invent it. " + CATEGORY_GUIDE + IMAGE_RULE
)


CROP_NOTE: Final = (
    " The picture is cropped to the one item being reported. Describe only the object in the "
    "middle and ignore anything else partly visible."
)


def focus_note(label: str | None) -> str:
    """Added to the prompt when the user chose one object. ``label`` comes from the
    detector's fixed vocabulary (checked by the caller), never from free text.

    The detector knows 80 everyday things and no keys, wallets, glasses or earbuds: it calls
    them the nearest thing it knows, often an electronic device. So its label is offered as
    a guess the picture can overrule.
    """
    if label is None:
        return CROP_NOTE
    return CROP_NOTE + (
        f" A simple object detector guessed '{label}'. It is often wrong, above all for keys, "
        "wallets, glasses, earbuds and cards: trust the picture, not the guess."
    )


SCHEMA: Final = json_object(
    title=TEXT,
    category={"type": "string", "enum": list(ItemCategory)},
    color=TEXT,
    description=TEXT,
    brand=TEXT,
    confidence={"type": "string", "enum": ["high", "medium", "low"]},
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
    ai: AIRouters,
    approved_jpeg: bytes,
    *,
    cloud_consent: bool = False,
    focus_label: str | None = None,
    cropped: bool = False,
    category_hint: ItemCategory | None = None,
) -> DescribePhotoResponse:
    """Suggested details. With ``cropped`` the image shows only the chosen object.

    ``category_hint`` is the category of the detector's label (``vision.labels``). It is
    used only when the model has no clear answer itself ("other", or low confidence): the
    detector has no class for many lost things and calls them the nearest one it knows, so
    letting it win turned wallets and keys into electronics. When the two disagree the
    answer is never reported as "high" confidence.
    """
    instructions = INSTRUCTIONS + (focus_note(focus_label) if cropped or focus_label else "")
    request = AIRequest(
        "describe_photo", instructions, (ImagePart(approved_jpeg, Sensitivity.PUBLIC),), SCHEMA
    )
    mode = CONSENTED_MODE if cloud_consent else MODE
    suggestion = ask(ai.for_mode(mode), request, REQUIRED, _read)
    if category_hint is None or suggestion.category is category_hint:
        return suggestion
    if suggestion.category is ItemCategory.OTHER or suggestion.confidence == "low":
        return suggestion.model_copy(update={"category": category_hint})
    if suggestion.confidence == "high":
        return suggestion.model_copy(update={"confidence": "medium"})
    return suggestion
