"""Match ranking contracts (``POST /items/{id}/matches``, architecture section 8.5, M0)."""

from pydantic import Field

from findback_contracts.ai import AIResult
from findback_contracts.common import ReadModel
from findback_contracts.enums import MatchTier


class RankedMatch(ReadModel):
    item_id: str
    tier: MatchTier = MatchTier.WEAK
    reason: str = ""
    differences: str = ""


class MatchResponse(AIResult):
    """Candidates ranked strong, then possible, then weak. Only real candidate IDs appear."""

    matches: list[RankedMatch] = Field(default_factory=list)
