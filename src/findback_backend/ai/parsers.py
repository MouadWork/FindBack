"""Defensive parsers for model replies, ported from the original ``src/lib/aiTasks.ts``.

Model output is untrusted: every value is type-checked, enum values are restricted
to known ones, lengths and counts are capped, and invented candidate IDs are
dropped. Ported behaviour is kept, with these documented differences:

* Replies larger than 64 KB are refused before parsing (decision P2-7).
* ``NaN``, ``Infinity`` and ``-Infinity`` are refused (P2-7); JSON has no such values.
* A reply whose JSON is not an object is refused. The original read missing fields
  from it and fell back to defaults, which for the photo check means "not
  sensitive"; refusing lets the caller use the documented fallback instead.

Flags use JavaScript truthiness (``Boolean(x)``) to match the original exactly, so
an empty list or object counts as true. The tasks (``ai.tasks``) call ``require_fields``
first, so a reply with a missing or mistyped field never reaches those defaults.
"""

import json
from collections.abc import Collection, Mapping
from typing import Any, Final, Literal, NoReturn

from findback_backend.ai.results import AIParseError, SensitiveCheckResult
from findback_backend.ai.untrusted import extract_json_string
from findback_backend.safety.static_tips import STATIC_CHAT_SAFETY_TIPS
from findback_contracts.ai import (
    DescribePhotoResponse,
    OwnershipQuestionsResponse,
    ScamCheckResponse,
)
from findback_contracts.enums import InferenceSource, ItemCategory, ItemType, MatchTier, RiskLevel
from findback_contracts.matches import MatchResponse, RankedMatch
from findback_contracts.search import SearchIntentResponse

MAX_RAW_AI_TEXT_BYTES: Final = 64 * 1024

DEFAULT_SENSITIVE_ADVICE: Final = (
    "Review the image and blur any faces, cards, license plates, or personal details "
    "before publishing."
)
DEFAULT_TITLE: Final = "Lost/Found Item"
DEFAULT_COLOR: Final = "unspecified"
DEFAULT_DESCRIPTION: Final = "Item shown in photo."
DEFAULT_MATCH_REASON: Final = "Similar item attributes."
DEFAULT_MATCH_DIFFERENCES: Final = "Verify ownership details before confirming."
# A match reason or difference is cut to this; the match schema asks the model for no more.
MATCH_TEXT_MAX: Final = 260

_VALID_CATEGORIES: Final = frozenset(c.value for c in ItemCategory)
_TIER_ORDER: Final = {MatchTier.STRONG: 0, MatchTier.POSSIBLE: 1, MatchTier.WEAK: 2}


def _reject_constant(name: str) -> NoReturn:
    raise AIParseError(f"model reply contains {name}, which is not valid JSON")


def _load_object(raw: str) -> dict[str, Any]:
    if len(raw.encode("utf-8", "surrogatepass")) > MAX_RAW_AI_TEXT_BYTES:
        raise AIParseError("model reply is larger than 64 KB")
    try:
        parsed = json.loads(extract_json_string(raw), parse_constant=_reject_constant)
        # Half a surrogate pair is valid JSON but not text that could be sent on.
        json.dumps(parsed, ensure_ascii=False).encode("utf-8")
    except AIParseError:
        raise
    except (ValueError, RecursionError) as exc:  # also huge numbers and deep nesting
        raise AIParseError("model reply is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise AIParseError("model reply is not a JSON object")
    return parsed


def require_fields(raw: str, fields: Mapping[str, type]) -> dict[str, Any]:
    """The reply as an object, or ``AIParseError`` unless every field has exactly its type."""
    parsed = _load_object(raw)
    for name, kind in fields.items():
        if type(parsed.get(name)) is not kind:
            raise AIParseError("model reply lacks a required field")
    return parsed


def js_truthy(value: object) -> bool:
    """JavaScript ``Boolean(value)`` for JSON values: only null, false, 0 and "" are false."""
    if value is None or value is False:
        return False
    if isinstance(value, int | float) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        return value != ""
    return True


def _text(value: object, *, min_len: int = 1, max_len: int, lower: bool = False) -> str | None:
    """Trimmed (optionally lowercased) and capped string, or None if unusable.

    None when the value is not a string or is shorter than ``min_len`` after trimming.
    Lowercasing happens before capping, in the original's order.
    """
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if len(trimmed) < min_len:
        return None
    return (trimmed.lower() if lower else trimmed)[:max_len]


def _choice[E: (ItemType, MatchTier)](enum: type[E], value: object) -> E | None:
    """The enum member whose value equals ``value`` exactly, else None."""
    if not isinstance(value, str):
        return None
    try:
        return enum(value)
    except ValueError:
        return None


def _strings(value: object) -> list[str]:
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _category(value: object) -> ItemCategory | None:
    raw = value.lower() if isinstance(value, str) else ""
    return ItemCategory(raw) if raw in _VALID_CATEGORIES else None


def parse_sensitive_check(
    raw: str,
    source: InferenceSource | None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
) -> SensitiveCheckResult:
    parsed = _load_object(raw)
    return SensitiveCheckResult(
        has_sensitive_data=js_truthy(parsed.get("hasSensitiveData")),
        is_id_or_bank_card=js_truthy(parsed.get("isIdOrBankCard")),
        detected_items=tuple(_strings(parsed.get("detectedItems"))[:8]),
        advice=_text(parsed.get("advice"), max_len=300) or DEFAULT_SENSITIVE_ADVICE,
        source=source,
        model=model,
        latency_ms=latency_ms,
    )


NO_BRAND: Final = frozenset({"unknown", "none", "n/a", "na", "no brand", "unbranded", "-"})


def _brand(value: object) -> str:
    """A readable brand, or empty: placeholders such as "unknown" are dropped."""
    text = _text(value, max_len=60) or ""
    return "" if text.strip().lower() in NO_BRAND else text


def _confidence(value: object) -> Literal["high", "medium", "low"]:
    text = value.strip().lower() if isinstance(value, str) else ""
    if text == "high":
        return "high"
    if text == "low":
        return "low"
    return "medium"


def parse_item_description(
    raw: str,
    source: InferenceSource | None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
) -> DescribePhotoResponse:
    parsed = _load_object(raw)
    return DescribePhotoResponse(
        title=_text(parsed.get("title"), min_len=3, max_len=120) or DEFAULT_TITLE,
        category=_category(parsed.get("category")) or ItemCategory.OTHER,
        color=_text(parsed.get("color"), max_len=40) or DEFAULT_COLOR,
        description=_text(parsed.get("description"), min_len=5, max_len=1500)
        or DEFAULT_DESCRIPTION,
        brand=_brand(parsed.get("brand")),
        confidence=_confidence(parsed.get("confidence")),
        source=source,
        model=model,
        latency_ms=latency_ms,
    )


def parse_questions(
    raw: str,
    source: InferenceSource | None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
) -> OwnershipQuestionsResponse:
    parsed = _load_object(raw)
    questions = [
        q for q in (_text(x, max_len=200) for x in _strings(parsed.get("questions"))) if q
    ][:3]
    if not questions:
        raise AIParseError("model returned no usable ownership questions")
    return OwnershipQuestionsResponse(
        questions=questions, source=source, model=model, latency_ms=latency_ms
    )


def parse_search_intent(
    raw: str,
    source: InferenceSource | None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
) -> SearchIntentResponse:
    parsed = _load_object(raw)
    keywords = [
        k for k in (_text(x, max_len=40, lower=True) for x in _strings(parsed.get("keywords"))) if k
    ][:8]
    return SearchIntentResponse(
        keywords=keywords,
        type=_choice(ItemType, parsed.get("type")),
        category=_category(parsed.get("category")),
        color=_text(parsed.get("color"), max_len=40, lower=True),
        campus_area=_text(parsed.get("campusArea"), max_len=60),
        source=source,
        model=model,
        latency_ms=latency_ms,
    )


def parse_match_ranking(
    raw: str,
    valid_ids: Collection[str],
    source: InferenceSource | None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
) -> MatchResponse:
    parsed = _load_object(raw)
    entries = parsed.get("matches")
    matches: list[RankedMatch] = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        item_id = entry.get("itemId")
        if not isinstance(item_id, str) or item_id not in valid_ids:
            continue  # invented or malformed candidate ID
        matches.append(
            RankedMatch(
                item_id=item_id,
                tier=_choice(MatchTier, entry.get("tier")) or MatchTier.WEAK,
                reason=_text(entry.get("reason"), max_len=MATCH_TEXT_MAX) or DEFAULT_MATCH_REASON,
                differences=_text(entry.get("differences"), max_len=MATCH_TEXT_MAX)
                or DEFAULT_MATCH_DIFFERENCES,
            )
        )
    matches.sort(key=lambda m: _TIER_ORDER[m.tier])
    return MatchResponse(
        method="ai_list_ranking",
        matches=matches,
        source=source,
        model=model,
        latency_ms=latency_ms,
    )


def parse_scam_check(
    raw: str,
    source: InferenceSource | None,
    *,
    model: str | None = None,
    latency_ms: int | None = None,
) -> ScamCheckResponse:
    parsed = _load_object(raw)
    is_suspicious = js_truthy(parsed.get("isSuspicious"))
    return ScamCheckResponse(
        is_suspicious=is_suspicious,
        risk_level=RiskLevel.WARNING if is_suspicious else RiskLevel.SAFE,
        reasons=_strings(parsed.get("reasons"))[:5],
        advice=_text(parsed.get("advice"), max_len=260) or STATIC_CHAT_SAFETY_TIPS[0],
        source=source,
        model=model,
        latency_ms=latency_ms,
    )
