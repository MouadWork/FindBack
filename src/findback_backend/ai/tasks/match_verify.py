"""Rate one lost-and-found pair: how likely is it the same physical object? Public fields only.

Used by the hybrid match (``ai.hybrid``): the rule-based comparison picks the
candidates, and this task rates each one on its own, from 0 to 10. One pair per call, a
single number to answer: a small local model (qwen2.5:1.5b) judged pairs far better this
way than when asked to rank a whole list or to say yes or no (see
``docs/matching_evaluation.md``). The answer is a number only, so no free AI text reaches
the user; the explanation shown with a match is built from the posts' own details.
"""

from dataclasses import dataclass
from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.common import DATA_RULE, ask, json_object
from findback_backend.ai.tasks.match_rank import CANDIDATE_DESCRIPTION_MAX, _public_fields
from findback_backend.ai.untrusted import untrusted_json
from findback_backend.domain.models import Item
from findback_contracts.enums import InferenceSource, ItemType

LIKELIHOOD_MAX: Final = 10
INSTRUCTIONS: Final = (
    "Someone lost an object and someone else found an object on a campus. Read both short "
    "notes. Rate from 0 to 10 how likely it is that they are the same physical object. 0 "
    "means clearly different kinds of object or a contradicting colour or brand. 10 means "
    "the same kind of object with matching colour and distinctive details. Different "
    "wording for the same thing (for example rucksack and backpack, navy and dark blue, fob "
    "and car key) is not a contradiction. A detail written in only one note is not a "
    "contradiction. Return JSON only: likelihood (a whole number from 0 to 10)." + DATA_RULE
)
SCHEMA: Final = json_object(likelihood={"type": "integer", "minimum": 0, "maximum": LIKELIHOOD_MAX})
REQUIRED: Final = {"likelihood": int}


@dataclass(frozen=True)
class Rating:
    likelihood: int  # 0 to LIKELIHOOD_MAX
    source: InferenceSource
    model: str
    latency_ms: int


def _read(reply: AIReply, fields: dict[str, Any]) -> Rating:
    value = fields["likelihood"]
    if not 0 <= value <= LIKELIHOOD_MAX:  # an exact int: require_fields refuses a boolean
        raise ValueError("likelihood out of range")
    return Rating(value, reply.source, reply.model, reply.latency_ms)


def rate_pair(ai: AIRouters, mode: AIMode, source: Item, candidate: Item) -> Rating:
    """0 (different objects) to 10 (same object). ``AIUnavailableError`` when no AI answers.

    The lost post is always shown first, whichever side the user started from.
    """
    lost, found = (source, candidate) if source.type is ItemType.LOST else (candidate, source)
    parts = (
        TextPart(
            untrusted_json("lost_note", _public_fields(lost, CANDIDATE_DESCRIPTION_MAX)),
            Sensitivity.PUBLIC,
        ),
        TextPart(
            untrusted_json("found_note", _public_fields(found, CANDIDATE_DESCRIPTION_MAX)),
            Sensitivity.PUBLIC,
        ),
    )
    request = AIRequest("match_verify", INSTRUCTIONS, parts, SCHEMA)
    return ask(ai.for_mode(mode), request, REQUIRED, _read)
