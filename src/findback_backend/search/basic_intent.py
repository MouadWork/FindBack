"""Local keyword parser: the original ``parseBasicSearchIntent``, ported line by line.

It is the search-intent fallback when no AI is available (architecture section 8.3)
and never calls an AI.
"""

import re
from dataclasses import dataclass
from typing import Final

from findback_contracts.enums import ItemCategory

STOP_WORDS: Final = frozenset(
    {
        "i", "my", "me", "we", "the", "a", "an", "in", "on", "at", "near", "around",
        "with", "and", "or", "for", "to", "of", "it", "is", "was", "yesterday", "today",
        "lost", "found", "item", "thing", "something",
    }
)  # fmt: skip

KNOWN_COLORS: Final = (
    "black", "white", "blue", "navy", "red", "green", "yellow", "gray", "grey",
    "brown", "silver", "gold", "pink", "purple", "orange", "beige",
)  # fmt: skip

# Checked in this order; the first hint that matches decides the category.
CATEGORY_HINTS: Final = (
    (
        re.compile(
            r"\b(phone|iphone|samsung|earbud|airpod|headphone|laptop|charger|cable|usb|tablet"
            r"|watch|smartwatch|mouse|keyboard|electronic)",
            re.IGNORECASE,
        ),
        ItemCategory.ELECTRONICS,
    ),
    (re.compile(r"\b(key|keys|keychain|fob|lanyard)", re.IGNORECASE), ItemCategory.KEYS),
    (
        re.compile(r"\b(bag|backpack|satchel|purse|tote|wallet|pouch)", re.IGNORECASE),
        ItemCategory.BAGS,
    ),
    (
        re.compile(
            r"\b(jacket|coat|hoodie|sweater|shirt|scarf|hat|cap|shoe|glove|cloth)", re.IGNORECASE
        ),
        ItemCategory.CLOTHING,
    ),
    (
        re.compile(r"\b(book|notebook|textbook|binder|folder|diary|journal)", re.IGNORECASE),
        ItemCategory.BOOKS,
    ),
    (
        re.compile(
            r"\b(bracelet|ring|necklace|earring|glasses|sunglasses|accessor)", re.IGNORECASE
        ),
        ItemCategory.ACCESSORIES,
    ),
    (re.compile(r"\b(ball|racket|bottle|gym|sport|helmet)", re.IGNORECASE), ItemCategory.SPORTS),
)

MAX_KEYWORDS: Final = 8
_NON_TOKEN = re.compile(r"[^a-z0-9\s-]")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class BasicSearchIntent:
    """Keywords plus any colour and category found. The type is never guessed."""

    keywords: tuple[str, ...]
    category: ItemCategory | None = None
    color: str | None = None


def parse_basic_search_intent(query_text: str) -> BasicSearchIntent:
    lower = query_text.lower()
    tokens = [
        token
        for token in _WHITESPACE.split(_NON_TOKEN.sub(" ", lower))
        if len(token) > 1 and token not in STOP_WORDS
    ]
    color = next((c for c in KNOWN_COLORS if c in tokens), None)
    category = next((cat for pattern, cat in CATEGORY_HINTS if pattern.search(lower)), None)
    # Like the original, the type stays unset so both lost and found posts show up.
    unique_keywords = tuple(dict.fromkeys(tokens))[:MAX_KEYWORDS]
    return BasicSearchIntent(
        keywords=unique_keywords,
        category=category,
        color="gray" if color == "grey" else color,
    )
