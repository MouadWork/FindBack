"""Match ranking contracts (``POST /items/{id}/matches``, architecture section 8.5, M0)."""

from typing import Literal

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


class SimpleMatchResponse(ReadModel):
    """``GET /items/{id}/matches/simple``: a deterministic comparison, never an AI ranking.

    Architecture section 8.5, B1: shown with its own label, never as an AI fallback.
    """

    method: Literal["simple_attribute_match"] = "simple_attribute_match"
    matches: list[SimpleMatch] = Field(default_factory=list)
