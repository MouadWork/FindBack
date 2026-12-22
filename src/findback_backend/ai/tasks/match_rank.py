"""Rank candidate items against a lost or found item. PREFER_CLOUD, public fields only.

Every text field is cut on its own, so the list is always valid JSON and always holds
every candidate (the original cut the whole list at 6,000 characters).

M5 (architecture section 8.5 and 8.6): when an item has objects detected on its approved,
public thumbnail, their labels are added as ``detectedObjects``, and each candidate also
gets ``sharedDetectedObjects`` and ``detectedObjectOverlap`` (labels in common with the
source, and their Jaccard overlap from 0 to 1). These are weak public hints for the AI;
they never rank anything by themselves, and without an AI there is still no ranking.
"""

from collections.abc import Sequence
from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import MATCH_TEXT_MAX, parse_match_ranking
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.common import DATA_RULE, TEXT, ask, json_object
from findback_backend.ai.untrusted import bounded, untrusted_json
from findback_backend.domain.models import Item
from findback_contracts.enums import DetectionStatus, MatchTier
from findback_contracts.limits import (
    CAMPUS_AREA_MAX,
    COLOR_MAX,
    DATE_LENGTH,
    MATCH_CANDIDATES_MAX,
    TITLE_MAX,
)
from findback_contracts.matches import MatchResponse

MODE: Final = AIMode.PREFER_CLOUD
SOURCE_DESCRIPTION_MAX: Final = 300  # both as in the original
CANDIDATE_DESCRIPTION_MAX: Final = 250

INSTRUCTIONS: Final = (
    "Rank how likely each candidate is the same object as the source lost or found item. "
    "Judge similarity only and never claim proof of ownership. Return JSON only: an object "
    "with the array matches, one entry per plausible candidate, each with itemId (copied "
    "from the candidate's id), tier (strong, possible or weak), reason, and differences "
    "(both short plain text, without links or contact details). detectedObjects, when "
    "present, are labels an automatic object detector found on the item's photo: weak "
    "hints that may be wrong or missing, never proof." + DATA_RULE
)
_TIER: Final = {"type": "string", "enum": list(MatchTier)}
# Bounded text and list: without them a small local model can repeat one phrase in a reason
# until the output cap, so the answer never completes (seen with qwen2.5:1.5b, Phase 12).
# Ollama enforces both bounds while generating. Gemini ignores maxLength; the parser still
# cuts every text to MATCH_TEXT_MAX, whatever the provider.
_SHORT_TEXT: Final = {"type": "string", "maxLength": MATCH_TEXT_MAX}
SCHEMA: Final = json_object(
    matches={
        "type": "array",
        "maxItems": MATCH_CANDIDATES_MAX,
        "items": json_object(itemId=TEXT, tier=_TIER, reason=_SHORT_TEXT, differences=_SHORT_TEXT),
    }
)
REQUIRED: Final = {"matches": list}


def detected_labels(item: Item) -> frozenset[str]:
    """Labels detected on the item's approved thumbnail (public; never a person)."""
    if item.detection is None or item.detection.status is not DetectionStatus.OK:
        return frozenset()
    return frozenset(found.label for found in item.detection.objects)


def object_overlap(source: frozenset[str], candidate: frozenset[str]) -> float:
    """Jaccard overlap of two label sets, two decimals; 0 when either is empty."""
    if not source or not candidate:
        return 0.0
    return round(len(source & candidate) / len(source | candidate), 2)


def _public_fields(
    item: Item, description_max: int, source_labels: frozenset[str] | None = None
) -> dict[str, object]:
    """What the public item page shows, without the poster's name, questions or photo.

    ``source_labels``: for a candidate, the source item's detected labels (M5).
    """
    fields: dict[str, object] = {
        "id": item.id,
        "type": item.type.value,
        "title": bounded(item.title, TITLE_MAX),
        "category": item.category.value,
        "color": bounded(item.color, COLOR_MAX),
        "description": bounded(item.description, description_max),
        "campusArea": bounded(item.campus_area, CAMPUS_AREA_MAX),
        "date": bounded(item.date, DATE_LENGTH),
    }
    labels = detected_labels(item)
    if labels:
        fields["detectedObjects"] = sorted(labels)
        if source_labels:
            fields["sharedDetectedObjects"] = sorted(labels & source_labels)
            fields["detectedObjectOverlap"] = object_overlap(source_labels, labels)
    return fields


def rank_matches(ai: AIRouters, source: Item, candidates: Sequence[Item]) -> MatchResponse:
    """At most ``MATCH_CANDIDATES_MAX`` candidates are ranked; each ID appears once at most."""
    ranked = candidates[:MATCH_CANDIDATES_MAX]
    valid_ids = {item.id for item in ranked}
    source_labels = detected_labels(source)

    def read(reply: AIReply, _fields: dict[str, Any]) -> MatchResponse:
        found = parse_match_ranking(
            reply.text, valid_ids, reply.source, model=reply.model, latency_ms=reply.latency_ms
        )
        # Sorted strongest first, so a repeated ID keeps its best tier.
        unique = {match.item_id: match for match in reversed(found.matches)}
        matches = [match for match in found.matches if unique[match.item_id] is match]
        return found.model_copy(update={"matches": matches})

    parts = (
        TextPart(
            untrusted_json("source_item", _public_fields(source, SOURCE_DESCRIPTION_MAX)),
            Sensitivity.PUBLIC,
        ),
        TextPart(
            untrusted_json(
                "candidate_items",
                [_public_fields(item, CANDIDATE_DESCRIPTION_MAX, source_labels) for item in ranked],
            ),
            Sensitivity.PUBLIC,
        ),
    )
    request = AIRequest("match_rank", INSTRUCTIONS, parts, SCHEMA)
    return ask(ai.for_mode(MODE), request, REQUIRED, read)
