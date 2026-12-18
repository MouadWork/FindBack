"""Match service (architecture section 8.5).

* ``rank``: AI matching (M0), as the hybrid of ``ai.hybrid``: the rule comparison
  picks the candidates and the AI rates each one. There is no AI result without an AI:
  if none answers, the caller gets ``503 matching_unavailable``, as in the original.
  Without the user's ``cloud_consent`` only the server's own AI is asked (LOCAL_ONLY);
  with it the cloud is preferred, public fields only (Q7, option b).
* ``simple``: the simple attribute match (B1). Deterministic, no AI, its own endpoint
  and label; it is never returned in place of an AI ranking.

Both use the same candidates: the newest open posts of the opposite type.
"""

from google.cloud import firestore

from findback_backend.ai.hybrid import hybrid_matches
from findback_backend.ai.modes import AIMode
from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.router import AIRouters
from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Item
from findback_backend.matching.simple import simple_matches
from findback_backend.policies.decision import DenyReason
from findback_backend.policies.matches import can_request_matches, is_match_candidate
from findback_backend.repositories.items import ItemRepository
from findback_backend.services.errors import ServiceError, check
from findback_contracts.enums import ItemType
from findback_contracts.errors import ErrorCode
from findback_contracts.limits import MATCH_CANDIDATES_MAX
from findback_contracts.matches import MatchResponse, SimpleMatchResponse


class MatchService:
    def __init__(self, client: firestore.Client, ai: AIRouters) -> None:
        self._ai = ai
        self._items = ItemRepository(client)

    def _source_and_candidates(self, actor: Actor | None, item_id: str) -> tuple[Item, list[Item]]:
        source = self._items.get(item_id)
        check(can_request_matches(actor, source))
        assert source is not None  # noqa: S101 (narrowed by the policy)
        opposite = ItemType.FOUND if source.type is ItemType.LOST else ItemType.LOST
        newest = self._items.newest_active(opposite, MATCH_CANDIDATES_MAX)
        return source, [item for item in newest if is_match_candidate(source, item)]

    def simple(self, actor: Actor | None, item_id: str) -> SimpleMatchResponse:
        """``GET /items/{id}/matches/simple``. Public like ``rank``; never calls an AI."""
        source, candidates = self._source_and_candidates(actor, item_id)
        return SimpleMatchResponse(matches=simple_matches(source, candidates))

    def rank(
        self, actor: Actor | None, item_id: str, *, cloud_consent: bool = False
    ) -> MatchResponse:
        """``POST /items/{id}/matches``. Public (A2); no AI call without a candidate."""
        source, candidates = self._source_and_candidates(actor, item_id)
        mode = AIMode.PREFER_CLOUD if cloud_consent else AIMode.LOCAL_ONLY
        try:
            return hybrid_matches(self._ai, source, candidates, mode=mode).response()
        except AIUnavailableError:
            raise ServiceError(
                DenyReason.INVALID_STATE, "matches.rank.ai", ErrorCode.MATCHING_UNAVAILABLE
            ) from None
