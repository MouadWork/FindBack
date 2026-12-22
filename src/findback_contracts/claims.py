"""Claim contracts (architecture section 7.1, claims area).

Answers follow D5: each 1-500 characters, at most 5. The rule that the number of
answers equals the number of the item's questions needs the item, so the claim
service checks it (Phase 3/4).
"""

from typing import Annotated

from pydantic import Field, StringConstraints

from findback_contracts import limits
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.enums import ClaimDecision, ClaimStatus

Answer = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=limits.ANSWER_MIN, max_length=limits.ANSWER_MAX
    ),
]
Answers = Annotated[list[Answer], Field(max_length=limits.ANSWERS_MAX)]


class ClaimCreateRequest(WriteModel):
    """``POST /items/{id}/claims``. The server sets claimant, finder, status and times."""

    answers: Answers = Field(default_factory=list)


class ClaimDecisionRequest(WriteModel):
    """``POST /claims/{id}/decision``."""

    decision: ClaimDecision


class ClaimView(ReadModel):
    """A claim as its claimant or finder sees it."""

    id: str
    item_id: str
    item_title: str = ""
    claimant_name: str = ""
    answers: list[str] = Field(default_factory=list)
    status: ClaimStatus = ClaimStatus.PENDING
    created_at: int = 0
    updated_at: int = 0


class FinderClaimView(ClaimView):
    """The finder's view also shows their private proof notes, for comparison."""

    expected_details: str = ""


class ClaimListResponse(ReadModel):
    claims: list[ClaimView] = Field(default_factory=list)


class FinderClaimListResponse(ReadModel):
    claims: list[FinderClaimView] = Field(default_factory=list)
