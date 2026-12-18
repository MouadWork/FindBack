"""Match ranking (architecture sections 7.1 and 8.5)."""

from typing import Annotated

from fastapi import APIRouter, Body

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import ServicesDep
from findback_backend.api.rate_limit import AiRateLimit
from findback_contracts.matches import MatchRequest, MatchResponse, SimpleMatchResponse

router = APIRouter(tags=["matches"], route_class=ApiRoute)


@router.post("/items/{item_id}/matches", response_model=MatchResponse)
def rank_matches(
    item_id: str,
    services: ServicesDep,
    _limit: AiRateLimit,
    request: Annotated[MatchRequest | None, Body()] = None,
) -> MatchResponse:
    """Public, as in the original (A2), and rate limited. Changes nothing.

    The body is optional: without it, as without consent, only the server's AI is asked.
    """
    consent = request is not None and request.cloud_consent
    return services.matches.rank(None, item_id, cloud_consent=consent)


@router.get("/items/{item_id}/matches/simple", response_model=SimpleMatchResponse)
def simple_matches(item_id: str, services: ServicesDep) -> SimpleMatchResponse:
    """Public like the ranking. Deterministic and without AI; reads only public fields."""
    return services.matches.simple(None, item_id)
