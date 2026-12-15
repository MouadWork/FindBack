"""Match service: basic AI ranking only (architecture section 8.5, stage M0).

There is no ranking without an AI: if none answers, the caller gets
``503 matching_unavailable``, as in the original.
"""

from google.cloud import firestore

from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.match_rank import rank_matches
from findback_backend.domain.actor import Actor
from findback_backend.policies.decision import DenyReason
from findback_backend.policies.matches import can_request_matches, is_match_candidate
from findback_backend.repositories.items import ItemRepository
from findback_backend.services.errors import ServiceError, check
from findback_contracts.enums import ItemType
from findback_contracts.errors import ErrorCode
from findback_contracts.limits import MATCH_CANDIDATES_MAX
from findback_contracts.matches import MatchResponse


class MatchService:
    def __init__(self, client: firestore.Client, ai: AIRouters) -> None:
        self._ai = ai
        self._items = ItemRepository(client)

    def rank(self, actor: Actor | None, item_id: str) -> MatchResponse:
        """``POST /items/{id}/matches``. Public (A2); no AI call without a candidate."""
        source = self._items.get(item_id)
        check(can_request_matches(actor, source))
        assert source is not None  # noqa: S101 (narrowed by the policy)
        opposite = ItemType.FOUND if source.type is ItemType.LOST else ItemType.LOST
        newest = self._items.newest_active(opposite, MATCH_CANDIDATES_MAX)
        candidates = [item for item in newest if is_match_candidate(source, item)]
        if not candidates:
            return MatchResponse()
        try:
            return rank_matches(self._ai, source, candidates)
        except AIUnavailableError:
            raise ServiceError(
                DenyReason.INVALID_STATE, "matches.rank.ai", ErrorCode.MATCHING_UNAVAILABLE
            ) from None
