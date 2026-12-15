"""Natural-language search (architecture section 7.1). The query is never stored or logged."""

from fastapi import APIRouter

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import ServicesDep
from findback_backend.api.rate_limit import AiRateLimit
from findback_contracts.search import SearchIntentRequest, SearchIntentResponse

router = APIRouter(tags=["search"], route_class=ApiRoute)


@router.post("/search/intent", response_model=SearchIntentResponse)
def search_intent(
    request: SearchIntentRequest, services: ServicesDep, _limit: AiRateLimit
) -> SearchIntentResponse:
    """Public and rate limited. Changes nothing: POST keeps the query out of URLs."""
    return services.search.intent(request)
