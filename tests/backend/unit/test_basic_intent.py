"""Local keyword parser, ported from the original ``parseBasicSearchIntent``."""

import pytest

from findback_backend.search.basic_intent import MAX_KEYWORDS, parse_basic_search_intent
from findback_contracts.enums import ItemCategory


def test_original_extracts_color_category_and_keywords_in_basic_intent_fallback() -> None:
    """Ported from src/lib/searchFilter.test.ts: filterItems > extracts color, category, and
    keywords in parseBasicSearchIntent fallback."""
    intent = parse_basic_search_intent("I lost black accessory bracelet")
    assert intent.color == "black"
    assert intent.category is ItemCategory.ACCESSORIES
    assert "bracelet" in intent.keywords
    assert "lost" not in intent.keywords


def test_grey_is_reported_as_gray() -> None:
    assert parse_basic_search_intent("grey hoodie").color == "gray"


def test_first_known_colour_in_list_order_wins() -> None:
    # KNOWN_COLORS lists "black" before "red".
    assert parse_basic_search_intent("red and black scarf").color == "black"


def test_category_hints_are_checked_in_order() -> None:
    # "keyboard" also starts with "key", but electronics is checked first.
    assert parse_basic_search_intent("wireless keyboard").category is ItemCategory.ELECTRONICS
    assert parse_basic_search_intent("my keychain").category is ItemCategory.KEYS
    assert parse_basic_search_intent("nothing special").category is None


def test_keywords_are_unique_in_order_and_capped() -> None:
    intent = parse_basic_search_intent("one two two three four five six seven eight nine ten")
    assert intent.keywords == ("one", "two", "three", "four", "five", "six", "seven", "eight")
    assert len(intent.keywords) == MAX_KEYWORDS


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("The wallet!!! near GATE-3", ("wallet", "gate-3")),
        ("a b c", ()),
        ("", ()),
        ("hôtel café", ("tel", "caf")),  # non a-z letters become separators, as in the original
    ],
)
def test_tokenisation(query: str, expected: tuple[str, ...]) -> None:
    assert parse_basic_search_intent(query).keywords == expected


def test_type_is_never_guessed() -> None:
    assert not hasattr(parse_basic_search_intent("found keys"), "type")
