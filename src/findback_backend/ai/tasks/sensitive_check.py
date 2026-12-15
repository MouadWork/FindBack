"""Does a photo show private data, an ID or a bank card? LOCAL_ONLY.

The photo is the original, before any blurring, so it is ``PRIVATE``.
"""

from dataclasses import replace
from typing import Any, Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.parsers import parse_sensitive_check
from findback_backend.ai.results import AIParseError, SensitiveCheckResult
from findback_backend.ai.router import AIReply, AIRouters
from findback_backend.ai.sensitivity import AIRequest, ImagePart, Sensitivity
from findback_backend.ai.tasks.common import FLAG, IMAGE_RULE, TEXT, TEXTS, ask, json_object

MODE: Final = AIMode.LOCAL_ONLY
DETECTED_ITEM_MAX: Final = 80

INSTRUCTIONS: Final = (
    "Inspect this lost-and-found photo for privacy. Return JSON only with the keys: "
    "hasSensitiveData (boolean: true if a face, student ID, passport, driver license, "
    "bank or credit card, phone number, email, address, license plate, or QR code or "
    "barcode is visible), isIdOrBankCard (boolean: true only if the main object is an ID "
    "document, passport, or bank, credit or debit card), detectedItems (array of short "
    "strings naming what is sensitive; empty if nothing is), and advice (short string)."
    + IMAGE_RULE
)
SCHEMA: Final = json_object(
    hasSensitiveData=FLAG, isIdOrBankCard=FLAG, detectedItems=TEXTS, advice=TEXT
)
REQUIRED: Final = {
    "hasSensitiveData": bool,
    "isIdOrBankCard": bool,
    "detectedItems": list,
    "advice": str,
}


def _read(reply: AIReply, fields: dict[str, Any]) -> SensitiveCheckResult:
    if not all(isinstance(item, str) for item in fields["detectedItems"]):
        raise AIParseError("detectedItems must hold text only")
    result = parse_sensitive_check(
        reply.text, reply.source, model=reply.model, latency_ms=reply.latency_ms
    )
    # A reply that contradicts itself is read the careful way.
    flagged = result.has_sensitive_data or result.is_id_or_bank_card or bool(result.detected_items)
    return replace(
        result,
        has_sensitive_data=flagged,
        detected_items=tuple(item[:DETECTED_ITEM_MAX] for item in result.detected_items),
    )


def check_photo(ai: AIRouters, jpeg: bytes) -> SensitiveCheckResult:
    request = AIRequest(
        "sensitive_check", INSTRUCTIONS, (ImagePart(jpeg, Sensitivity.PRIVATE),), SCHEMA
    )
    return ask(ai.for_mode(MODE), request, REQUIRED, _read)
