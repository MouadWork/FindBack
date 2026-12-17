"""Simple attribute match (architecture section 8.5, B1): deterministic, no AI."""

import itertools
from dataclasses import replace

import pytest

from findback_backend.domain.models import Item
from findback_backend.matching import simple
from findback_backend.matching.simple import compare, days_after_loss, simple_matches, words
from findback_contracts.enums import ItemCategory
from tests.backend.unit.ai.test_match_detection import detection
from tests.backend.unit.policies._samples import found_item, lost_item

FOUND = found_item()  # "Black Wireless Earbuds Case", electronics, black, Science Library


def lost(**changes: object) -> Item:
    earbuds = {
        "title": "Black wireless earbuds",
        "category": ItemCategory.ELECTRONICS,
        "color": "Black",
        "description": "Lost my earbuds in a black charging case.",
        "campus_area": "Library",
        "date": "2026-11-27",
    }
    return replace(lost_item(), **(earbuds | changes))  # type: ignore[arg-type]


# --- Words ---------------------------------------------------------------------------


def test_words_are_normalised() -> None:
    assert words("Black KEYS, keyring & a Glass bottle 2026") == {
        "black", "key", "keyring", "glass", "bottle"
    }  # fmt: skip


def test_filler_and_short_words_are_ignored() -> None:
    assert words("I lost it near the bus, it was found today") == {"bus"}


def test_words_of_other_alphabets_count() -> None:
    assert words("Café clé محفظة") == {"café", "clé", "محفظة"}


# --- One comparison --------------------------------------------------------------------


def test_the_obvious_pair_agrees_on_every_detail() -> None:
    match = compare(lost(), FOUND)
    assert (match.item_id, match.title) == (FOUND.id, FOUND.title)
    assert match.same_category is True
    assert match.shared_words == ["black", "case", "earbud", "wireless"]
    assert (match.same_color, match.same_campus_area, match.days_after_loss) == (True, True, 1)
    assert match.dates_fit is True
    assert match.shared_objects == []
    assert match.score == 3 + 6 + 2 + 1 + 1


def test_the_direction_of_the_comparison_does_not_matter() -> None:
    there = compare(lost(), FOUND)
    back = compare(FOUND, lost())
    assert back.days_after_loss == there.days_after_loss == 1
    assert back.score == there.score


def test_found_before_it_was_lost_is_a_difference() -> None:
    match = compare(lost(date="2026-12-05"), FOUND)
    assert (match.days_after_loss, match.dates_fit) == (-7, False)
    assert match.score == compare(lost(), FOUND).score - 1


def test_far_apart_dates_earn_nothing() -> None:
    assert compare(lost(date="2026-10-29"), FOUND).dates_fit is True  # 30 days
    assert compare(lost(date="2026-10-28"), FOUND).dates_fit is False
    assert compare(lost(date="2026-10-01"), FOUND).score == compare(lost(), FOUND).score - 1


@pytest.mark.parametrize("field", ["color", "campus_area"])
def test_a_blank_detail_cannot_be_compared(field: str) -> None:
    match = compare(lost(**{field: ""}), FOUND)
    assert getattr(match, f"same_{field}") is None


def test_different_details_are_reported_as_different() -> None:
    match = compare(lost(color="white", campus_area="Gym"), FOUND)
    assert (match.same_color, match.same_campus_area) == (False, False)


def test_an_unreadable_date_cannot_be_compared() -> None:
    assert days_after_loss(lost(date="soon"), FOUND) is None
    assert compare(lost(date="soon"), FOUND).dates_fit is None


def test_shared_detected_objects_add_points() -> None:
    plain = compare(lost(), FOUND)
    seen = compare(
        replace(lost(), detection=detection("cell phone", "backpack")),
        replace(FOUND, detection=detection("backpack")),
    )
    assert seen.shared_objects == ["backpack"]
    assert seen.score == plain.score + 2


def test_only_public_fields_are_compared() -> None:
    """Questions and the poster's name never count (secrets are not even on Item)."""
    other = replace(FOUND, questions=("Black wireless earbuds?",), owner_name="Black Earbuds")
    assert compare(lost(), other) == compare(lost(), FOUND)


def test_shared_words_are_limited() -> None:
    long = "alpha bravo charlie delta echo foxtrot golf hotel"
    match = compare(lost(description=long), replace(FOUND, description=long))
    assert len(match.shared_words) == simple.MAX_SHARED_WORDS
    assert match.score == 3 + simple.WORD_POINTS_MAX + 2 + 1 + 1


# --- The list ---------------------------------------------------------------------------


def test_unrelated_posts_are_not_listed() -> None:
    bottle = lost_item()  # "Blue Water Bottle", other, blue, Building B
    assert simple_matches(bottle, [FOUND]) == []


def test_another_category_needs_two_shared_words() -> None:
    one_word = lost(category=ItemCategory.BAGS, title="Black bag", description="", color="")
    two_words = lost(category=ItemCategory.BAGS, title="Wireless earbuds", description="")
    assert simple_matches(one_word, [FOUND]) == []
    assert [m.item_id for m in simple_matches(two_words, [FOUND])] == [FOUND.id]


def test_the_same_category_alone_is_not_enough() -> None:
    bare = lost(title="Thing", description="", color="", campus_area="", date="2026-01-01")
    assert compare(bare, FOUND).score == 3
    assert simple_matches(bare, [FOUND]) == []


def candidates() -> list[Item]:
    return [
        replace(FOUND, id="c-far", date="2026-12-20"),
        replace(FOUND, id="b-near", date="2026-11-28"),
        replace(FOUND, id="a-near", date="2026-11-28"),
        replace(FOUND, id="weak", color="white", campus_area="Gym"),
    ]


def test_the_order_is_score_then_date_gap_then_id() -> None:
    found = simple_matches(lost(), candidates())
    assert [match.item_id for match in found] == ["a-near", "b-near", "c-far", "weak"]


def test_the_order_never_depends_on_the_input_order() -> None:
    expected = simple_matches(lost(), candidates())
    for order in itertools.permutations(candidates()):
        assert simple_matches(lost(), order) == expected


def test_at_most_ten_are_listed() -> None:
    many = [replace(FOUND, id=f"f{n:02}") for n in range(15)]
    found = simple_matches(lost(), many)
    assert [match.item_id for match in found] == [f"f{n:02}" for n in range(10)]
