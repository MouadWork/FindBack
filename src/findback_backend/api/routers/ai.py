"""Writing help for posts (architecture section 7.1)."""

from fastapi import APIRouter

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_backend.api.rate_limit import AiRateLimit
from findback_contracts.ai import OwnershipQuestionsRequest, OwnershipQuestionsResponse

router = APIRouter(tags=["ai"], route_class=ApiRoute)


@router.post("/ai/ownership-questions", response_model=OwnershipQuestionsResponse)
def ownership_questions(
    request: OwnershipQuestionsRequest,
    _actor: CurrentActor,
    services: ServicesDep,
    _limit: AiRateLimit,
) -> OwnershipQuestionsResponse:
    return services.safety.ownership_questions(request)
