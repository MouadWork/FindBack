"""Rank candidate items against a lost or found item. PREFER_CLOUD, public fields only.

Every text field is cut on its own, so the list is always valid JSON and always holds
every candidate (the original cut the whole list at 6,000 characters).
"""

from collections.abc import Sequence
from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_match_ranking
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.common import DATA_RULE, TEXT, ask, json_object
from findback_backend.ai.untrusted import bounded, untrusted_json
from findback_backend.domain.models import Item
from findback_contracts.enums import MatchTier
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
    "(both short plain text, without links or contact details)." + DATA_RULE
)
_TIER: Final = {"type": "string", "enum": list(MatchTier)}
SCHEMA: Final = json_object(
    matches={
        "type": "array",
        "items": json_object(itemId=TEXT, tier=_TIER, reason=TEXT, differences=TEXT),
    }
)
REQUIRED: Final = {"matches": list}


def _public_fields(item: Item, description_max: int) -> dict[str, str]:
    """What the public item page shows, without the poster's name, questions or photo."""
    return {
        "id": item.id,
        "type": item.type.value,
        "title": bounded(item.title, TITLE_MAX),
        "category": item.category.value,
        "color": bounded(item.color, COLOR_MAX),
        "description": bounded(item.description, description_max),
        "campusArea": bounded(item.campus_area, CAMPUS_AREA_MAX),
        "date": bounded(item.date, DATE_LENGTH),
    }


def rank_matches(ai: AIRouters, source: Item, candidates: Sequence[Item]) -> MatchResponse:
    """At most ``MATCH_CANDIDATES_MAX`` candidates are ranked; each ID appears once at most."""
    ranked = candidates[:MATCH_CANDIDATES_MAX]
    valid_ids = {item.id for item in ranked}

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
                [_public_fields(item, CANDIDATE_DESCRIPTION_MAX) for item in ranked],
            ),
            Sensitivity.PUBLIC,
        ),
    )
    request = AIRequest("match_rank", INSTRUCTIONS, parts, SCHEMA)
    return ask(ai.for_mode(MODE), request, REQUIRED, read)
