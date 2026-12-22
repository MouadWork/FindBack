"""Reports: create only (architecture section 7.1)."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, IdempotencyKey, ServicesDep
from findback_backend.api.rate_limit import WRITE_LIMITED
from findback_backend.api.responses import idempotent_response
from findback_contracts.common import CreatedResponse
from findback_contracts.reports import ReportCreateRequest

router = APIRouter(tags=["reports"], route_class=ApiRoute)


@router.post(
    "/reports", status_code=201, response_model=CreatedResponse, dependencies=WRITE_LIMITED
)
def create_report(
    request: ReportCreateRequest,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.reports.create(actor, request, idempotency_key))
