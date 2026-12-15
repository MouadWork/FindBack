"""Turn a sentence into search filters.

Without consent the query is ``PRIVATE`` and stays on the server (LOCAL_ONLY), whatever
its language or script: Darija is often written in Latin letters, so the script alone
says nothing about what the user meant to share. With consent it goes to the cloud
(CLOUD_ONLY), as in the original.
"""

import re
from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_search_intent
from findback_backend.ai.results import AIParseError
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.common import DATA_RULE, TEXT, TEXTS, ask, json_object
from findback_backend.ai.untrusted import bounded, untrusted_json
from findback_contracts.enums import ItemCategory
from findback_contracts.limits import SEARCH_QUERY_MAX
from findback_contracts.search import SearchIntentResponse

# The original's range plus the other Arabic blocks (supplements, presentation forms).
_ARABIC_SCRIPT = re.compile(
    "[\\u0600-\\u06ff\\u0750-\\u077f\\u0870-\\u08ff\\ufb50-\\ufdff\\ufe70-\\ufefc]"
)

INSTRUCTIONS: Final = (
    "Extract lost-and-found search filters, in English, from a student's search query. "
    "Translate Arabic or Darija words (in Arabic or Latin letters) into English keywords. "
    "Return JSON only with: keywords (array of short English words), type (lost, found, or "
    "an empty string), category (one of "
    + ", ".join(ItemCategory)
    + ", or an empty string), color and campusArea (an empty string if not mentioned)."
    + DATA_RULE
)
SCHEMA: Final = json_object(keywords=TEXTS, type=TEXT, category=TEXT, color=TEXT, campusArea=TEXT)
REQUIRED: Final = {"keywords": list}


def has_arabic_script(text: str) -> bool:
    return _ARABIC_SCRIPT.search(text) is not None


def _read(reply: AIReply, _fields: dict[str, Any]) -> SearchIntentResponse:
    found = parse_search_intent(
        reply.text, reply.source, model=reply.model, latency_ms=reply.latency_ms
    )
    if not (found.keywords or found.type or found.category or found.color or found.campus_area):
        raise AIParseError("no search filter found")  # it would match every item
    return found


def extract_search_intent(
    ai: AIRouters, query: str, *, cloud_consent: bool
) -> SearchIntentResponse:
    mode = AIMode.CLOUD_ONLY if cloud_consent else AIMode.LOCAL_ONLY
    sensitivity = Sensitivity.PUBLIC if cloud_consent else Sensitivity.PRIVATE
    data = {"query": bounded(query, SEARCH_QUERY_MAX)}
    part = TextPart(untrusted_json("search", data), sensitivity)
    request = AIRequest("search_intent", INSTRUCTIONS, (part,), SCHEMA)
    return ask(ai.for_mode(mode), request, REQUIRED, _read)
