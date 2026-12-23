"""Writing help for posts (architecture section 7.1) and which AI features work now."""

from fastapi import APIRouter

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_backend.api.rate_limit import AiRateLimit
from findback_contracts.ai import (
    AiFeaturesResponse,
    OwnershipQuestionsRequest,
    OwnershipQuestionsResponse,
)

router = APIRouter(tags=["ai"], route_class=ApiRoute)


@router.get("/ai/features", response_model=AiFeaturesResponse)
def ai_features(services: ServicesDep) -> AiFeaturesResponse:
    """Public: yes or no per feature, so pages never offer what cannot work. Runs no AI."""
    return services.ai_features()


@router.post("/ai/ownership-questions", response_model=OwnershipQuestionsResponse)
def ownership_questions(
    request: OwnershipQuestionsRequest,
    _actor: CurrentActor,
    services: ServicesDep,
    _limit: AiRateLimit,
) -> OwnershipQuestionsResponse:
    return services.safety.ownership_questions(request)
