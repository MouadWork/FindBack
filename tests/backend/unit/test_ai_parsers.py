"""Defensive parsers for model replies (ported; P2-7 limits).

The original tests passed ``InferenceSource.ON_DEVICE`` / ``IN_CLOUD``; the ports use
the architecture's ``LOCAL_SERVER`` / ``CLOUD_GEMINI`` sources.
"""

import json

import pytest

from findback_backend.ai.parsers import (
    DEFAULT_COLOR,
    DEFAULT_DESCRIPTION,
    DEFAULT_MATCH_DIFFERENCES,
    DEFAULT_MATCH_REASON,
    DEFAULT_SENSITIVE_ADVICE,
    DEFAULT_TITLE,
    MAX_RAW_AI_TEXT_BYTES,
    js_truthy,
    parse_item_description,
    parse_match_ranking,
    parse_questions,
    parse_scam_check,
    parse_search_intent,
    parse_sensitive_check,
)
from findback_backend.ai.results import AIParseError
from findback_backend.safety.static_tips import STATIC_CHAT_SAFETY_TIPS
from findback_contracts.enums import InferenceSource, ItemCategory, ItemType, MatchTier, RiskLevel

LOCAL = InferenceSource.LOCAL_SERVER
CLOUD = InferenceSource.CLOUD_GEMINI


# --- Ported original tests ---------------------------------------------------------------


def test_original_validates_sensitive_photo_check_and_id_bank_card_blocking_flag() -> None:
    """Ported from src/lib/aiTasks.test.ts: aiTasks JSON parsing & safety guards > validates
    sensitive photo check and ID/bank-card blocking flag."""
    parsed = parse_sensitive_check(
        '{"hasSensitiveData":true,"isIdOrBankCard":true,"detectedItems":["Student ID card"],'
        '"advice":"Do not publish ID cards."}',
        LOCAL,
    )
    assert parsed.has_sensitive_data is True
    assert parsed.is_id_or_bank_card is True
    assert parsed.detected_items == ("Student ID card",)
    assert parsed.source is LOCAL


def test_original_normalizes_invalid_category_to_other_in_item_description() -> None:
    """Ported from src/lib/aiTasks.test.ts: aiTasks JSON parsing & safety guards > normalizes
    invalid category to other in item description."""
    desc = parse_item_description(
        '{"title":"Blue Flask","category":"invalid_cat","color":"blue",'
        '"description":"Metal bottle near library."}',
        CLOUD,
    )
    assert desc.category is ItemCategory.OTHER
    assert desc.source is CLOUD


def test_original_filters_unknown_candidate_ids_and_sorts_match_tiers() -> None:
    """Ported from src/lib/aiTasks.test.ts: aiTasks JSON parsing & safety guards > filters
    unknown candidate IDs and sorts match tiers."""
    ranked = parse_match_ranking(
        json.dumps(
            {
                "matches": [
                    {"itemId": "hallucinated", "tier": "strong", "reason": "x", "differences": "y"},
                    {
                        "itemId": "item_b",
                        "tier": "weak",
                        "reason": "same color",
                        "differences": "different area",
                    },
                    {
                        "itemId": "item_a",
                        "tier": "strong",
                        "reason": "same model and area",
                        "differences": "none",
                    },
                ]
            }
        ),
        {"item_a", "item_b"},
        CLOUD,
    )
    assert [m.item_id for m in ranked.matches] == ["item_a", "item_b"]
    assert ranked.matches[0].tier is MatchTier.STRONG


def test_original_parses_ownership_questions_and_rejects_empty_lists() -> None:
    """Ported from src/lib/aiTasks.test.ts: aiTasks JSON parsing & safety guards > parses
    ownership questions and rejects empty lists."""
    ok = parse_questions(
        '{"questions":["What sticker is inside?","What color is the strap?"]}', LOCAL
    )
    assert len(ok.questions) == 2
    with pytest.raises(AIParseError):
        parse_questions('{"questions":[]}', None)


def test_original_parses_search_intent_and_scam_warning_json() -> None:
    """Ported from src/lib/aiTasks.test.ts: aiTasks JSON parsing & safety guards > parses
    search intent and scam warning JSON."""
    search = parse_search_intent(
        '{"keywords":["charger","usbc"],"type":"lost","category":"electronics"}', LOCAL
    )
    assert search.keywords == ["charger", "usbc"]
    assert search.type is ItemType.LOST

    scam = parse_scam_check(
        '{"isSuspicious":true,"reasons":["Asks for SMS code"],"advice":"Never share OTP codes."}',
        LOCAL,
    )
    assert scam.is_suspicious is True
    assert scam.risk_level is RiskLevel.WARNING


# --- P2-7: size cap, NaN/Infinity, non-object replies ---------------------------------------


def _padded_reply(total_bytes: int) -> str:
    head, tail = '{"questions":["What is inside?"],"pad":"', '"}'
    return head + "x" * (total_bytes - len(head) - len(tail)) + tail


def test_reply_of_exactly_64_kb_is_accepted() -> None:
    reply = _padded_reply(MAX_RAW_AI_TEXT_BYTES)
    assert len(reply.encode("utf-8")) == MAX_RAW_AI_TEXT_BYTES
    assert parse_questions(reply, LOCAL).questions == ["What is inside?"]


def test_reply_over_64_kb_is_refused_before_parsing() -> None:
    with pytest.raises(AIParseError, match="64 KB"):
        parse_questions(_padded_reply(MAX_RAW_AI_TEXT_BYTES + 1), LOCAL)


def test_size_cap_counts_utf8_bytes_not_characters() -> None:
    reply = '{"questions":["é"],"pad":"' + "é" * (MAX_RAW_AI_TEXT_BYTES // 2) + '"}'
    assert len(reply) < MAX_RAW_AI_TEXT_BYTES < len(reply.encode("utf-8"))
    with pytest.raises(AIParseError, match="64 KB"):
        parse_questions(reply, LOCAL)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinity_are_refused(constant: str) -> None:
    with pytest.raises(AIParseError, match="not valid JSON"):
        parse_sensitive_check(f'{{"hasSensitiveData": {constant}}}', LOCAL)


@pytest.mark.parametrize("raw", ["", "not json", '{"a":', "{'a': 1}"])
def test_invalid_json_is_refused(raw: str) -> None:
    with pytest.raises(AIParseError):
        parse_scam_check(raw, LOCAL)


@pytest.mark.parametrize("raw", ["[]", "null", "1", '"text"', "true"])
def test_json_that_is_not_an_object_is_refused(raw: str) -> None:
    # The original read defaults from such replies ("not sensitive" for a photo check).
    with pytest.raises(AIParseError, match="not a JSON object"):
        parse_sensitive_check(raw, LOCAL)


# --- JavaScript truthiness (Boolean(x)) ---------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        (False, False),
        (0, False),
        (0.0, False),
        (-0.0, False),
        ("", False),
        (True, True),
        (1, True),
        (-1, True),
        (0.5, True),
        ("false", True),
        ("0", True),
        ([], True),
        ({}, True),
    ],
)
def test_js_truthy(value: object, expected: bool) -> None:
    assert js_truthy(value) is expected


def test_flags_use_javascript_truthiness() -> None:
    result = parse_sensitive_check('{"hasSensitiveData":[],"isIdOrBankCard":"false"}', LOCAL)
    assert result.has_sensitive_data is True
    assert result.is_id_or_bank_card is True
    assert parse_scam_check('{"isSuspicious":{}}', LOCAL).is_suspicious is True
    assert parse_scam_check('{"isSuspicious":0}', LOCAL).risk_level is RiskLevel.SAFE


# --- Caps, defaults and restricted values ---------------------------------------------------


def test_sensitive_check_caps_and_defaults() -> None:
    reply = json.dumps({"detectedItems": [str(i) for i in range(12)] + [5], "advice": "  "})
    result = parse_sensitive_check(reply, None)
    assert result.has_sensitive_data is False
    assert result.detected_items == tuple(str(i) for i in range(8))
    assert result.advice == DEFAULT_SENSITIVE_ADVICE
    long_advice = parse_sensitive_check(json.dumps({"advice": "a" * 400}), None).advice
    assert long_advice == "a" * 300


def test_item_description_defaults_and_caps() -> None:
    empty = parse_item_description('{"title":"ab","description":"tiny","color":" "}', None)
    assert (empty.title, empty.color, empty.description) == (
        DEFAULT_TITLE,
        DEFAULT_COLOR,
        DEFAULT_DESCRIPTION,
    )
    big = parse_item_description(
        json.dumps(
            {"title": "t" * 200, "color": "c" * 50, "description": "d" * 2000, "category": "KEYS"}
        ),
        None,
    )
    assert (len(big.title), len(big.color), len(big.description)) == (120, 40, 1500)
    assert big.category is ItemCategory.KEYS  # category is compared in lowercase


def test_questions_are_trimmed_capped_and_limited_to_three() -> None:
    reply = json.dumps({"questions": ["  q1  ", "", 7, "q" * 300, "q4", "q5"]})
    assert parse_questions(reply, None).questions == ["q1", "q" * 200, "q4"]


def test_search_intent_keywords_are_lowercased_capped_and_limited() -> None:
    reply = json.dumps(
        {"keywords": ["  USB-C  ", "", 3] + [f"k{i}" for i in range(10)] + ["x" * 50]}
    )
    keywords = parse_search_intent(reply, None).keywords
    assert keywords[0] == "usb-c"
    assert len(keywords) == 8


@pytest.mark.parametrize("bad", ["LOST", "misc", 1, ["lost"], {"lost": 1}, None])
def test_search_intent_type_must_be_exactly_lost_or_found(bad: object) -> None:
    assert parse_search_intent(json.dumps({"type": bad}), None).type is None


def test_search_intent_optional_fields() -> None:
    result = parse_search_intent(
        json.dumps({"color": "  Navy ", "campusArea": " " + "A" * 80, "category": "bags"}), None
    )
    assert result.color == "navy"
    assert result.campus_area == "A" * 60
    assert result.category is ItemCategory.BAGS
    assert parse_search_intent("{}", None).model_dump(
        exclude={"source", "model", "latency_ms"}
    ) == {
        "keywords": [],
        "type": None,
        "category": None,
        "color": None,
        "campusArea": None,
    }


def test_match_ranking_skips_malformed_entries_and_defaults_fields() -> None:
    reply = json.dumps(
        {
            "matches": [
                "item_a",
                ["item_a"],
                {"itemId": 7},
                {"itemId": "item_a", "tier": ["strong"], "reason": " ", "differences": 3},
                {"itemId": "item_b", "tier": "possible", "reason": "r" * 300},
            ]
        }
    )
    ranked = parse_match_ranking(reply, ["item_a", "item_b"], CLOUD, model="m", latency_ms=12)
    assert [(m.item_id, m.tier) for m in ranked.matches] == [
        ("item_b", MatchTier.POSSIBLE),
        ("item_a", MatchTier.WEAK),
    ]
    assert ranked.matches[0].reason == "r" * 260
    assert ranked.matches[1].reason == DEFAULT_MATCH_REASON
    assert ranked.matches[1].differences == DEFAULT_MATCH_DIFFERENCES
    assert (ranked.model, ranked.latency_ms) == ("m", 12)


def test_match_ranking_keeps_order_within_a_tier() -> None:
    reply = json.dumps({"matches": [{"itemId": i, "tier": "weak"} for i in ("c", "a", "b")]})
    assert [m.item_id for m in parse_match_ranking(reply, {"a", "b", "c"}, None).matches] == [
        "c",
        "a",
        "b",
    ]


def test_match_ranking_without_a_list_returns_no_matches() -> None:
    assert parse_match_ranking('{"matches": {"itemId": "a"}}', {"a"}, None).matches == []


def test_scam_check_caps_and_defaults() -> None:
    result = parse_scam_check(
        json.dumps({"reasons": ["r1", 2, "r2", "r3", "r4", "r5", "r6"]}), None
    )
    assert result.reasons == ["r1", "r2", "r3", "r4", "r5"]
    assert result.advice == STATIC_CHAT_SAFETY_TIPS[0]
    assert result.risk_level is RiskLevel.SAFE
    assert parse_scam_check(json.dumps({"advice": "a" * 300}), None).advice == "a" * 260
