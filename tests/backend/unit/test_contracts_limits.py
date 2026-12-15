"""Write-model limits at their boundaries: original rules, D5 and P2-4."""

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from findback_contracts import limits
from findback_contracts.ai import DescribePhotoRequest, OwnershipQuestionsRequest
from findback_contracts.chats import MessageCreateRequest
from findback_contracts.claims import ClaimCreateRequest
from findback_contracts.items import ItemCreateRequest, ItemUpdateRequest
from findback_contracts.reports import ReportCreateRequest
from findback_contracts.search import SearchIntentRequest
from findback_contracts.secrets import ItemSecretUpdateRequest

CONTENT: dict[str, Any] = {
    "title": "Blue bag",
    "category": "bags",
    "color": "blue",
    "description": "Left near the gym.",
    "campusArea": "Gym",
    "date": "2026-11-27",
}
ITEM_CREATE: dict[str, Any] = {**CONTENT, "type": "found"}
ITEM_UPDATE: dict[str, Any] = {**CONTENT, "status": "active"}
JPEG = "data:image/jpeg;base64,"

# (model, valid base payload, field, min length, max length)
STRING_LIMITS: list[tuple[type[BaseModel], dict[str, Any], str, int, int]] = [
    *[
        (model, base, field, low, high)
        for model, base in ((ItemCreateRequest, ITEM_CREATE), (ItemUpdateRequest, ITEM_UPDATE))
        for field, low, high in (
            ("title", limits.TITLE_MIN, limits.TITLE_MAX),
            ("color", limits.COLOR_MIN, limits.COLOR_MAX),
            ("description", limits.DESCRIPTION_MIN, limits.DESCRIPTION_MAX),
            ("campusArea", limits.CAMPUS_AREA_MIN, limits.CAMPUS_AREA_MAX),
        )
    ],
    (ItemCreateRequest, ITEM_CREATE, "expectedDetails", 0, limits.SECRET_MAX),
    (ItemSecretUpdateRequest, {"expectedDetails": ""}, "expectedDetails", 0, limits.SECRET_MAX),
    (MessageCreateRequest, {"text": "hi"}, "text", limits.MESSAGE_MIN, limits.MESSAGE_MAX),
    (
        ReportCreateRequest,
        {"targetType": "item", "targetId": "abc", "reason": "spam post"},
        "targetId",
        limits.REPORT_TARGET_ID_MIN,
        limits.REPORT_TARGET_ID_MAX,
    ),
    (
        ReportCreateRequest,
        {"targetType": "item", "targetId": "abc", "reason": "spam post"},
        "reason",
        limits.REPORT_REASON_MIN,
        limits.REPORT_REASON_MAX,
    ),
    (OwnershipQuestionsRequest, {"title": "Blue bag"}, "title", limits.TITLE_MIN, limits.TITLE_MAX),
    (OwnershipQuestionsRequest, {"title": "Blue bag"}, "description", 0, limits.DESCRIPTION_MAX),
]
IDS = [f"{m.__name__}.{f}" for m, _, f, _, _ in STRING_LIMITS]


def build(model: type[BaseModel], base: dict[str, Any], **changes: Any) -> BaseModel:
    return model.model_validate({**base, **changes})


@pytest.mark.parametrize(("model", "base", "field", "low", "high"), STRING_LIMITS, ids=IDS)
def test_string_length_boundaries(
    model: type[BaseModel], base: dict[str, Any], field: str, low: int, high: int
) -> None:
    for length in (low, high):
        build(model, base, **{field: "a" * length})
    with pytest.raises(ValidationError):
        build(model, base, **{field: "a" * (high + 1)})
    if low > 0:
        with pytest.raises(ValidationError):
            build(model, base, **{field: "a" * (low - 1)})


@pytest.mark.parametrize(("model", "base", "field", "low", "high"), STRING_LIMITS, ids=IDS)
def test_limits_apply_after_trimming(
    model: type[BaseModel], base: dict[str, Any], field: str, low: int, high: int
) -> None:
    padded = build(model, base, **{field: "  " + "a" * high + "\n"})
    assert padded.model_dump(by_alias=True)[field] == "a" * high
    if low > 0:
        with pytest.raises(ValidationError):
            build(model, base, **{field: " " * (low + 5)})


# --- Questions (D5): each 3-200 characters, at most 5 ----------------------------------------


@pytest.mark.parametrize(
    ("model", "base"), [(ItemCreateRequest, ITEM_CREATE), (ItemUpdateRequest, ITEM_UPDATE)]
)
def test_question_limits(model: type[BaseModel], base: dict[str, Any]) -> None:
    low, high = limits.QUESTION_MIN, limits.QUESTION_MAX
    build(model, base, questions=[])
    build(model, base, questions=["a" * low, "a" * high] + ["abc"] * 3)
    for bad in (
        ["a" * (low - 1)],
        ["a" * (high + 1)],
        ["   "],
        ["abc"] * (limits.QUESTIONS_MAX + 1),
    ):
        with pytest.raises(ValidationError):
            build(model, base, questions=bad)
    trimmed = build(model, base, questions=["  What is inside?  "])
    assert trimmed.model_dump()["questions"] == ["What is inside?"]


# --- Answers (D5): each 1-500 characters, at most 5 ------------------------------------------


def test_answer_limits() -> None:
    low, high = limits.ANSWER_MIN, limits.ANSWER_MAX
    assert ClaimCreateRequest.model_validate({}).answers == []
    ClaimCreateRequest.model_validate({"answers": ["a" * low, "a" * high, "x", "y", "z"]})
    for bad in ([""], ["  "], ["a" * (high + 1)], ["x"] * (limits.ANSWERS_MAX + 1)):
        with pytest.raises(ValidationError):
            ClaimCreateRequest.model_validate({"answers": bad})


# --- Dates (P2-4): a real date written YYYY-MM-DD ---------------------------------------------


@pytest.mark.parametrize("date", ["2026-11-27", "2024-02-29", "2000-01-01", " 2026-11-27 "])
def test_real_dates_are_accepted(date: str) -> None:
    assert build(ItemCreateRequest, ITEM_CREATE, date=date).model_dump()["date"] == date.strip()


@pytest.mark.parametrize(
    "date",
    [
        "",
        "2026-02-30",
        "2025-02-29",
        "2026-13-01",
        "2026-00-10",
        "2026-11-7",
        "2026/11/27",
        "20261127",
        "27-11-2026",
        "2026-11-27T10:00",
        "\uff12\uff10\uff12\uff16-\uff11\uff11-\uff12\uff17",  # full-width digits
        "\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0667",  # Arabic-Indic digits
    ],
)
def test_invalid_dates_are_refused(date: str) -> None:
    for model, base in ((ItemCreateRequest, ITEM_CREATE), (ItemUpdateRequest, ITEM_UPDATE)):
        with pytest.raises(ValidationError):
            build(model, base, date=date)


# --- Thumbnails (original rules + approval token, section 8.4) --------------------------------


def test_thumbnail_size_limit() -> None:
    at_limit = JPEG + "A" * (limits.THUMBNAIL_MAX_CHARS - len(JPEG))
    build(ItemCreateRequest, ITEM_CREATE, thumbnailDataUrl=at_limit, approvalToken="t")
    with pytest.raises(ValidationError):
        build(ItemCreateRequest, ITEM_CREATE, thumbnailDataUrl=at_limit + "A", approvalToken="t")


@pytest.mark.parametrize("prefix", ["data:image/jpeg;base64,", "data:image/png;base64,"])
def test_jpeg_and_png_thumbnails_are_accepted(prefix: str) -> None:
    build(ItemCreateRequest, ITEM_CREATE, thumbnailDataUrl=prefix + "AAAA", approvalToken="t")


@pytest.mark.parametrize(
    "url",
    [
        "data:image/gif;base64,AAAA",
        "https://example.com/a.jpg",
        "AAAA",
        "data:image/svg+xml,<svg/>",
    ],
)
def test_other_thumbnails_are_refused(url: str) -> None:
    with pytest.raises(ValidationError):
        build(ItemCreateRequest, ITEM_CREATE, thumbnailDataUrl=url, approvalToken="t")
    with pytest.raises(ValidationError):
        DescribePhotoRequest.model_validate({"thumbnailDataUrl": url, "approvalToken": "t"})


@pytest.mark.parametrize("changes", [{"thumbnailDataUrl": JPEG + "AAAA"}, {"approvalToken": "t"}])
def test_thumbnail_and_approval_token_go_together(changes: dict[str, str]) -> None:
    for model, base in ((ItemCreateRequest, ITEM_CREATE), (ItemUpdateRequest, ITEM_UPDATE)):
        with pytest.raises(ValidationError, match="together"):
            build(model, base, **changes)


# --- Enums and other required values ----------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [("type", "misc"), ("category", "food"), ("category", "BAGS"), ("type", None)],
)
def test_enum_values_are_restricted(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        build(ItemCreateRequest, ITEM_CREATE, **{field: value})


def test_update_status_and_report_target_are_restricted() -> None:
    with pytest.raises(ValidationError):
        build(ItemUpdateRequest, ITEM_UPDATE, status="lost")
    with pytest.raises(ValidationError):
        ReportCreateRequest.model_validate(
            {"targetType": "user", "targetId": "abc", "reason": "spam post"}
        )


@pytest.mark.parametrize("query", ["", "   ", "\n"])
def test_empty_search_query_is_refused(query: str) -> None:
    with pytest.raises(ValidationError):
        SearchIntentRequest.model_validate({"query": query})


def test_search_query_has_at_most_300_characters() -> None:
    for query in ("x" * 300, " " * 9 + "\u0628" * 300):  # counted after trimming
        assert len(SearchIntentRequest.model_validate({"query": query}).query) == 300
    with pytest.raises(ValidationError):
        SearchIntentRequest.model_validate({"query": "x" * 301})


def test_search_query_and_consent() -> None:
    request = SearchIntentRequest.model_validate({"query": " black wallet ", "cloudConsent": True})
    assert (request.query, request.cloud_consent) == ("black wallet", True)
    assert SearchIntentRequest.model_validate({"query": "x"}).cloud_consent is False
