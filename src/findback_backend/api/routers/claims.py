"""Claims: submit, list, view and decide (architecture section 7.1)."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, IdempotencyKey, ServicesDep
from findback_backend.api.rate_limit import WRITE_LIMITED
from findback_backend.api.responses import idempotent_response
from findback_contracts.claims import (
    ClaimCreateRequest,
    ClaimDecisionRequest,
    ClaimListResponse,
    ClaimView,
    FinderClaimListResponse,
)
from findback_contracts.common import CreatedResponse
from findback_contracts.enums import ClaimRole

router = APIRouter(tags=["claims"], route_class=ApiRoute)


@router.post(
    "/items/{item_id}/claims",
    status_code=201,
    response_model=CreatedResponse,
    dependencies=WRITE_LIMITED,
)
def submit_claim(
    item_id: str,
    request: ClaimCreateRequest,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.claims.submit(actor, item_id, request, idempotency_key))


@router.get("/claims", response_model=ClaimListResponse | FinderClaimListResponse)
def list_claims(
    role: ClaimRole, actor: CurrentActor, services: ServicesDep
) -> ClaimListResponse | FinderClaimListResponse:
    """``role=claimant``: my claims. ``role=finder``: claims on my items, with the secret."""
    if role is ClaimRole.FINDER:
        return services.claims.list_as_finder(actor)
    return services.claims.list_as_claimant(actor)


@router.get("/claims/{claim_id}", response_model=ClaimView)
def get_claim(claim_id: str, actor: CurrentActor, services: ServicesDep) -> ClaimView:
    return services.claims.get(actor, claim_id)


@router.post("/claims/{claim_id}/decision", response_model=ClaimView, dependencies=WRITE_LIMITED)
def decide_claim(
    claim_id: str,
    request: ClaimDecisionRequest,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.claims.decide(actor, claim_id, request, idempotency_key))
