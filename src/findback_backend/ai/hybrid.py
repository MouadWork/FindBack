"""Hybrid matching: rule-based candidates, each rated by the AI on its own.

1. The rule-based comparison (``simple.compare``) picks the candidates: only posts it
   would list (shared category or words, enough score), best first, at most
   ``VERIFY_MAX``. A candidate with nothing in common never reaches the AI, so the AI
   cannot add an unrelated post.
2. The AI rates each of them from 0 to 10 (``match_verify.rate_pair``), one call per pair.
3. A candidate stays only if the AI finds it more likely than not (``LIKELY``). The list is
   ordered by that rating, then by the rule score.

The explanation shown for a hybrid match is the rule comparison's own details, never AI
text. Without an AI the hybrid raises ``AIUnavailableError``: the caller says the AI is
unavailable and offers the rule-based comparison under its own label (architecture B1).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from findback_backend.ai.modes import AIMode
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.match_verify import Rating, rate_pair
from findback_backend.domain.models import Item
from findback_backend.matching.simple import simple_matches
from findback_contracts.enums import InferenceSource, MatchTier
from findback_contracts.matches import MatchResponse, RankedMatch, SimpleMatch

VERIFY_MAX: Final = 5  # AI calls per request, at most
LIKELY: Final = 5  # out of 10: kept when the AI finds it at least as likely as not
STRONG: Final = 8  # out of 10: shown as a strong match


@dataclass(frozen=True)
class HybridMatch:
    item_id: str
    details: SimpleMatch
    rating: Rating

    @property
    def likelihood(self) -> int:
        return self.rating.likelihood

    @property
    def tier(self) -> MatchTier:
        return MatchTier.STRONG if self.likelihood >= STRONG else MatchTier.POSSIBLE


@dataclass(frozen=True)
class HybridResult:
    matches: list[HybridMatch]  # kept, best first
    ratings: list[Rating]  # every rating made, kept or not

    def response(self) -> MatchResponse:
        """The API answer. It names the cloud if any rating was made there."""
        sources = {rating.source for rating in self.ratings}
        source = None
        if sources:
            cloud = InferenceSource.CLOUD_GEMINI
            source = cloud if cloud in sources else InferenceSource.LOCAL_SERVER
        models = sorted({rating.model for rating in self.ratings})
        return MatchResponse(
            source=source,
            model=", ".join(models) or None,
            latency_ms=sum(rating.latency_ms for rating in self.ratings) if self.ratings else None,
            matches=[
                RankedMatch(
                    item_id=match.item_id,
                    tier=match.tier,
                    likelihood=match.likelihood,
                    details=match.details,
                )
                for match in self.matches
            ],
        )


def hybrid_matches(
    ai: AIRouters,
    source: Item,
    candidates: Sequence[Item],
    *,
    mode: AIMode = AIMode.LOCAL_ONLY,
) -> HybridResult:
    """``AIUnavailableError`` if any rating fails: never a partial list.

    No AI call at all when the rule comparison lists no candidate.
    """
    by_id = {item.id: item for item in candidates}
    shortlist = simple_matches(source, candidates)[:VERIFY_MAX]
    rated = [
        HybridMatch(match.item_id, match, rate_pair(ai, mode, source, by_id[match.item_id]))
        for match in shortlist
    ]
    kept = [match for match in rated if match.likelihood >= LIKELY]
    kept.sort(key=lambda m: (-m.likelihood, -m.details.score, m.item_id))
    return HybridResult(kept, [match.rating for match in rated])
