"""Small helpers that drive the services the way the API will."""

import uuid
from typing import Any

from findback_backend.domain.actor import Actor
from findback_contracts.claims import ClaimCreateRequest, ClaimDecisionRequest
from findback_contracts.enums import ClaimDecision
from findback_contracts.items import ItemCreateRequest
from tests.backend.integration.conftest import Services
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER

__all__ = ["ATTACKER", "CLAIMANT", "FINDER", "accepted_chat", "found_item", "key", "submit"]


def key() -> str:
    return str(uuid.uuid4())


def item_request(**changes: Any) -> ItemCreateRequest:
    data: dict[str, Any] = {
        "type": "found",
        "title": "Black Wireless Earbuds Case",
        "category": "electronics",
        "color": "black",
        "description": "Found near the main science library steps.",
        "campusArea": "Science Library",
        "date": "2026-11-28",
        "questions": ["What sticker is inside the lid?"],
        "expectedDetails": "Has a green star sticker inside.",
    }
    data.update(changes)
    return ItemCreateRequest.model_validate(data)


def found_item(svc: Services, *, owner: Actor = FINDER, **changes: Any) -> str:
    return svc.items.create(owner, item_request(**changes), key()).response.id


def submit(svc: Services, item_id: str, claimant: Actor = CLAIMANT, answers: int = 1) -> str:
    request = ClaimCreateRequest(answers=["Green star sticker"] * answers)
    return svc.claims.submit(claimant, item_id, request, key()).response.id


def accepted_chat(svc: Services) -> tuple[str, str]:
    """A found item with an accepted claim: returns (item_id, chat_id)."""
    item_id = found_item(svc)
    claim_id = submit(svc, item_id)
    decision = ClaimDecisionRequest(decision=ClaimDecision.ACCEPTED)
    svc.claims.decide(FINDER, claim_id, decision, key())
    return item_id, claim_id
