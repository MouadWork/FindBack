"""Browse filtering, ported from the original ``filterItems`` (architecture C4)."""

from dataclasses import replace

import pytest

from findback_backend.domain.models import Item
from findback_backend.search.filters import filter_items
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType
from findback_contracts.search import ItemSearchFilters

# The two sample items of the original src/lib/searchFilter.test.ts.
EARBUDS = Item(
    id="1",
    owner_uid="u1",
    owner_name="Amine",
    type=ItemType.FOUND,
    title="Black Sony Earbuds",
    category=ItemCategory.ELECTRONICS,
    color="black",
    description="Found near Science Library entrance.",
    campus_area="Science Library",
    date="2026-11-27",
    status=ItemStatus.ACTIVE,
    questions=("What sticker?",),
    created_at=1000,
    updated_at=1000,
)
BOTTLE = Item(
    id="2",
    owner_uid="u2",
    owner_name="Mouad",
    type=ItemType.LOST,
    title="Blue Hydro Water Bottle",
    category=ItemCategory.OTHER,
    color="blue",
    description="Left in Cafeteria Hall B.",
    campus_area="Cafeteria",
    date="2026-11-28",
    status=ItemStatus.RETURNED,
    questions=(),
    created_at=2000,
    updated_at=2000,
)
SAMPLE = [EARBUDS, BOTTLE]
DEFAULTS = ItemSearchFilters()


def ids(items: list[Item]) -> list[str]:
    return [item.id for item in items]


def test_original_filters_active_items_by_default_and_matches_type_category_color_area() -> None:
    """Ported from src/lib/searchFilter.test.ts: filterItems > filters active items by default
    and matches type/category/color/area."""
    assert ids(filter_items(SAMPLE, DEFAULTS)) == ["1"]
    by_color = filter_items(
        SAMPLE,
        DEFAULTS.model_copy(update={"status": "all", "color": "blue", "campus_area": "cafeteria"}),
    )
    assert ids(by_color) == ["2"]


def test_original_filters_by_extracted_keywords_and_date_range() -> None:
    """Ported from src/lib/searchFilter.test.ts: filterItems > filters by extracted keywords
    and date range."""
    filters = DEFAULTS.model_copy(
        update={"keywords": ["earbuds"], "date_from": "2026-11-26", "date_to": "2026-11-28"}
    )
    assert ids(filter_items(SAMPLE, filters)) == ["1"]


# --- Further parity cases ----------------------------------------------------------------


def test_defaults_match_the_original_defaults() -> None:
    assert DEFAULTS.model_dump(by_alias=True) == {
        "queryText": "",
        "keywords": [],
        "type": "all",
        "category": "all",
        "color": "",
        "campusArea": "",
        "dateFrom": "",
        "dateTo": "",
        "status": "active",
    }


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        ({"status": "all"}, ["1", "2"]),
        ({"status": "returned"}, ["2"]),
        ({"status": "all", "type": "lost"}, ["2"]),
        ({"status": "all", "category": "electronics"}, ["1"]),
        ({"status": "all", "color": "  BLACK "}, ["1"]),
        ({"status": "all", "campus_area": "library"}, ["1"]),
    ],
)
def test_attribute_filters(update: dict[str, object], expected: list[str]) -> None:
    assert ids(filter_items(SAMPLE, DEFAULTS.model_copy(update=update))) == expected


def test_date_range_is_inclusive_and_compared_as_text() -> None:
    both = DEFAULTS.model_copy(update={"status": "all"})
    assert ids(filter_items(SAMPLE, both.model_copy(update={"date_from": "2026-11-28"}))) == ["2"]
    assert ids(filter_items(SAMPLE, both.model_copy(update={"date_to": "2026-11-27"}))) == ["1"]
    exact = both.model_copy(update={"date_from": "2026-11-27", "date_to": "2026-11-27"})
    assert ids(filter_items(SAMPLE, exact)) == ["1"]


def test_query_text_is_used_when_there_are_no_keywords() -> None:
    both = DEFAULTS.model_copy(update={"status": "all"})
    assert ids(filter_items(SAMPLE, both.model_copy(update={"query_text": "Hydro"}))) == ["2"]
    # Any one matching token is enough; one-character tokens are ignored.
    found = filter_items(SAMPLE, both.model_copy(update={"query_text": "x sony bottle"}))
    assert ids(found) == ["1", "2"]
    assert ids(filter_items(SAMPLE, both.model_copy(update={"query_text": "a b"}))) == ["1", "2"]


def test_keywords_take_priority_over_query_text() -> None:
    filters = DEFAULTS.model_copy(
        update={"status": "all", "query_text": "earbuds", "keywords": ["bottle"]}
    )
    assert ids(filter_items(SAMPLE, filters)) == ["2"]


def test_category_value_is_part_of_the_searched_text() -> None:
    filters = DEFAULTS.model_copy(update={"keywords": ["electronics"]})
    assert ids(filter_items(SAMPLE, filters)) == ["1"]


def test_no_match_returns_nothing_and_input_order_is_kept() -> None:
    assert filter_items(SAMPLE, DEFAULTS.model_copy(update={"keywords": ["umbrella"]})) == []
    newer = replace(EARBUDS, id="3")
    assert ids(filter_items([newer, EARBUDS], DEFAULTS)) == ["3", "1"]
