"""Match contracts (``POST /items/{id}/matches``, architecture section 8.5, M0 and B1).

The AI matching is a hybrid (as-built amendment, ``docs/matching_evaluation.md``): the
rule-based comparison picks the candidates and the AI rates each one. Its explanation is
the comparison's own ``details``, never AI text.
"""

from typing import Final, Literal

from pydantic import Field, StrictBool

from findback_contracts.ai import AIResult
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.enums import MatchTier

LIKELIHOOD_MAX: Final = 10


class MatchRequest(WriteModel):
    """``POST /items/{id}/matches``; the body may be left out.

    ``cloud_consent``: the user allows this one comparison to be sent to the cloud AI
    (public fields only). Without it only the FindBack server's own AI is asked. Only a
    JSON ``true`` is consent: "yes", "1" or 1 are refused, never read as a yes.
    """

    cloud_consent: StrictBool = False


class SimpleMatch(ReadModel):
    """One candidate and exactly which public details it shares with the source.

    ``days_after_loss`` is the found post's date minus the lost post's date (negative:
    found before it was lost); ``dates_fit`` says whether the server counts that gap as
    fitting. ``None`` in a field means it could not be compared.
    """

    item_id: str
    title: str
    score: int = Field(ge=0)
    same_category: bool
    shared_words: list[str] = Field(default_factory=list)
    same_color: bool | None = None
    same_campus_area: bool | None = None
    days_after_loss: int | None = None
    dates_fit: bool | None = None
    shared_objects: list[str] = Field(default_factory=list)


class RankedMatch(ReadModel):
    """A hybrid match: ``likelihood`` is the AI's rating (0 to 10) and ``details`` the rule
    comparison that explains it. ``reason`` and ``differences`` are free AI text, which
    the hybrid never fills; they stay for clients of the earlier list ranking."""

    item_id: str
    tier: MatchTier = MatchTier.WEAK
    reason: str = ""
    differences: str = ""
    likelihood: int | None = Field(default=None, ge=0, le=LIKELIHOOD_MAX)
    details: SimpleMatch | None = None


class MatchResponse(AIResult):
    """Candidates best first. Only real candidate IDs appear.

    ``source``: the cloud when any rating was made there, otherwise the server's own AI;
    ``None`` when no candidate needed a rating. ``method``: ``ai_list_ranking`` only for
    the earlier whole-list ranking, kept as the measured baseline of the evaluation tool.
    """

    method: Literal["hybrid_ai_check", "ai_list_ranking"] = "hybrid_ai_check"
    matches: list[RankedMatch] = Field(default_factory=list)


class SimpleMatchResponse(ReadModel):
    """``GET /items/{id}/matches/simple``: a deterministic comparison, never an AI ranking.

    Architecture section 8.5, B1: shown with its own label, never as an AI fallback.
    """

    method: Literal["simple_attribute_match"] = "simple_attribute_match"
    matches: list[SimpleMatch] = Field(default_factory=list)
