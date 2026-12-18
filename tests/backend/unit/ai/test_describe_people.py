"""A photo suggestion never names a person (``ai/tasks/describe_photo.py``).

Found in the Phase 13 live run and measured on the CC0 photos: the local vision model
titled a found backpack "Hiker with backpack". A suggestion becomes public post text, so
any title or description that names a person is dropped and left for the user.
"""

import json

import pytest

from findback_backend.ai.router import AIReply
from findback_backend.ai.tasks.describe_photo import _read, mentions_people, without_people
from findback_contracts.ai import DescribePhotoResponse
from findback_contracts.enums import InferenceSource, ItemCategory


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Hiker with backpack", True),
        ("A person in waders and a backpack", True),
        ("Woman with Umbrella", True),
        ("a black umbrella with a PERSON holding it", True),
        ("A blue bag she left behind", True),
        ("A man's watch", True),
        ("Grey hiking backpack", False),  # "hiking" is not "hiker"
        ("Black over-ear headphones", False),
        ("Leather handbag with two handles", False),  # "handles" holds "he" inside a word
        ("Shoes on a bench", False),
        ("A womens-size jacket", False),  # not the whole word "women"
    ],
)
def test_person_words_count_only_as_whole_words(text: str, named: bool) -> None:
    assert mentions_people(text) is named


def suggestion(
    title: str = "Grey hiking backpack",
    description: str = "A grey backpack with a rolled sleeping mat strapped on top.",
) -> DescribePhotoResponse:
    return DescribePhotoResponse(
        title=title,
        description=description,
        color="Grey",
        category=ItemCategory.BAGS,
        source=InferenceSource.LOCAL_SERVER,
    )


def test_a_clean_suggestion_is_unchanged() -> None:
    clean = suggestion()
    assert without_people(clean) is clean
    assert clean.withheld_fields == []


def test_a_title_naming_a_person_is_withheld_and_the_rest_kept() -> None:
    result = without_people(suggestion(title="Hiker with backpack"))
    assert result.title == ""
    assert result.withheld_fields == ["title"]
    assert result.description.startswith("A grey backpack")
    assert (result.category, result.color) == (ItemCategory.BAGS, "Grey")
    assert result.source is InferenceSource.LOCAL_SERVER


def test_both_texts_can_be_withheld() -> None:
    result = without_people(
        suggestion(title="Woman with umbrella", description="A woman holds a black umbrella.")
    )
    assert (result.title, result.description) == ("", "")
    assert result.withheld_fields == ["title", "description"]


def test_the_task_reader_applies_the_rule_to_the_models_answer() -> None:
    answer = {
        "title": "Hiker with backpack",
        "category": "bags",
        "color": "blue",
        "description": "A large backpack with a rolled-up sleeping mat.",
    }
    reply = AIReply(
        text=json.dumps(answer), source=InferenceSource.LOCAL_SERVER, model="vision-m", latency_ms=5
    )
    result = _read(reply, answer)
    assert result.title == ""
    assert result.withheld_fields == ["title"]
    assert result.description == answer["description"]
    assert result.model == "vision-m"


def test_the_wire_name_is_camel_case() -> None:
    dumped = without_people(suggestion(title="Hiker")).model_dump(mode="json")
    assert dumped["withheldFields"] == ["title"]
