"""Display helpers and the frontend configuration."""

import pytest

from findback_contracts.enums import ItemType
from findback_contracts.limits import ITEMS_LIST_MAX
from findback_contracts.matches import SimpleMatch
from findback_frontend.api_client import UNREACHABLE, ApiError
from findback_frontend.config import API_URL_VAR, ConfigError, load_config, parse_api_url
from findback_frontend.presentation import (
    build_report,
    error_text,
    nice_date,
    posted_on,
    safe_thumbnail,
    short,
    simple_match_lines,
    stats_of,
    validation_messages,
)
from tests.frontend.fake_backend import THUMB, item, public

VALID_REPORT = {
    "type": "lost",
    "title": "Red keys",
    "category": "keys",
    "color": "Red",
    "campusArea": "Library",
    "date": "2026-12-14",
    "description": "Three keys on a ring.",
    "expectedDetails": "",
}


def test_stats_count_only_what_the_api_returned() -> None:
    items = [
        public(item("1", type="lost")),
        public(item("2", type="lost")),
        public(item("3", type="found")),
        public(item("4", type="found", status="returned")),
    ]
    stats = stats_of(items)
    assert (stats.lost_open, stats.found_open, stats.returned, stats.total) == (2, 1, 1, 4)
    assert not stats.capped


def test_stats_say_when_the_list_limit_was_reached() -> None:
    items = [public(item(str(n))) for n in range(ITEMS_LIST_MAX)]
    assert stats_of(items).capped


def test_error_text_prefers_friendly_text_then_the_backend_message() -> None:
    assert "cannot be reached" in error_text(ApiError(0, UNREACHABLE, ""))
    assert error_text(ApiError(409, "conflict", "Already done.")) == "Already done."
    assert error_text(ApiError(500, "http_500", "")).startswith("Something went wrong")


def test_the_matching_error_names_the_ai_check_and_its_no_ai_alternative() -> None:
    # Since the hybrid (H1) the AI no longer ranks a list; the generic error text used the
    # old "AI ranking" wording while the matches page said "AI check".
    text = error_text(ApiError(503, "matching_unavailable", ""))
    assert text.startswith("The AI check is unavailable")
    assert "AI ranking" not in text
    assert "Compare details (no AI)" in text


def test_only_approved_image_data_urls_are_shown() -> None:
    assert safe_thumbnail(THUMB) == THUMB
    assert safe_thumbnail("data:image/png;base64,AAAA") is not None
    assert safe_thumbnail("javascript:alert(1)") is None
    assert safe_thumbnail("https://tracker.test/x.png") is None
    assert safe_thumbnail(None) is None


def test_dates_and_text_are_formatted_for_people() -> None:
    assert nice_date("2026-12-14") == "14 Dec 2026"
    assert nice_date("not a date") == "not a date"
    assert posted_on(0) == ""
    assert posted_on(1_765_000_000_000) == "06 Dec 2025"
    assert short("abc", 10) == "abc"
    assert short("a" * 20, 10) == "a" * 9 + "…"


def test_a_valid_report_becomes_the_shared_create_request() -> None:
    request, problems = build_report(VALID_REPORT)
    assert problems == []
    assert request is not None
    assert request.type is ItemType.LOST
    assert request.campus_area == "Library"


def test_an_invalid_report_gives_one_friendly_line_per_field() -> None:
    request, problems = build_report(VALID_REPORT | {"title": "a", "color": "", "date": ""})
    assert request is None
    assert problems == [
        "Title: use 3 to 120 characters.",
        "Colour: use 1 to 40 characters.",
        "Date: pick a real date.",
    ]


def test_a_photo_without_its_approval_token_is_refused_by_the_contract() -> None:
    request, problems = build_report(VALID_REPORT | {"thumbnailDataUrl": THUMB})
    assert request is None
    assert problems
    assert problems[0].startswith("Form:")


def test_validation_messages_handle_unknown_entries() -> None:
    assert validation_messages([{"loc": ("other",), "msg": "odd"}, {"loc": ("other",)}]) == [
        "Form: odd."
    ]
    assert validation_messages([{}]) == ["Form: is not valid."]


def test_build_report_survives_an_error_without_details(monkeypatch: pytest.MonkeyPatch) -> None:
    import findback_frontend.presentation as presentation

    class Broken:
        @staticmethod
        def model_validate(_fields: object) -> None:
            raise ValueError("no details")

    monkeypatch.setattr(presentation, "ItemCreateRequest", Broken)
    assert build_report({}) == (None, ["Some fields are not valid."])


@pytest.mark.parametrize(
    "value",
    [
        "ftp://localhost:8000",
        "http://",
        "http://localhost:8000/api",
        "http://user:pw@localhost:8000",
        "http://localhost:8000?x=1",
        "http://localhost:8000#top",
    ],
)
def test_the_api_url_must_be_a_plain_origin(value: str) -> None:
    with pytest.raises(ConfigError):
        parse_api_url(value)


def test_the_config_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_config().api_url == "http://localhost:8000"
    monkeypatch.setenv(API_URL_VAR, " http://127.0.0.1:9000/ ")
    config = load_config()
    assert config.api_url == "http://127.0.0.1:9000"
    assert config.dev_login_url == "http://127.0.0.1:9000/api/v1/auth/dev/login"
    assert config.logout_complete_url("a b&c") == (
        "http://127.0.0.1:9000/api/v1/auth/logout/complete?ticket=a+b%26c"
    )


# --- simple attribute match ---------------------------------------------------------------


def simple(**values: object) -> SimpleMatch:
    return SimpleMatch.model_validate(
        {"itemId": "b", "title": "t", "score": 4, "sameCategory": True} | values
    )


def test_details_that_could_not_be_compared_are_left_out() -> None:
    assert simple_match_lines(simple()) == (["Same category"], [])


@pytest.mark.parametrize(
    ("days", "fits", "line", "agrees"),
    [
        (0, True, "Found on the day it was lost", True),
        (1, True, "Found 1 day after it was lost", True),
        (30, True, "Found 30 days after it was lost", True),
        (45, False, "Found 45 days after it was lost", False),
        (-1, False, "Dated 1 day before the loss", False),
    ],
)
def test_the_date_follows_the_servers_verdict(
    days: int, fits: bool, line: str, agrees: bool
) -> None:
    agreeing, differing = simple_match_lines(simple(daysAfterLoss=days, datesFit=fits))
    assert (line in agreeing, line in differing) == (agrees, not agrees)


def test_a_different_category_is_a_difference() -> None:
    agreeing, differing = simple_match_lines(
        simple(sameCategory=False, sharedWords=["key", "red"], sameCampusArea=True)
    )
    assert agreeing == ["Both mention: key, red", "Same campus area"]
    assert differing == ["Different category"]
