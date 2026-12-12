"""Operational endpoints (public)."""

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import ServicesDep
from findback_backend.api.errors import RETRY_AFTER_SECONDS, TEMPORARILY_UNAVAILABLE, ApiError
from findback_contracts.ops import HealthResponse

router = APIRouter(tags=["ops"], route_class=ApiRoute)


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe. It returns no configuration or dependency details."""
    return HealthResponse()


@router.get("/ready", response_model=HealthResponse)
async def ready(services: ServicesDep) -> HealthResponse:
    """Readiness probe: one short Firestore read. A failure is 503 and reveals nothing."""
    try:
        await run_in_threadpool(services.ping)
    except Exception as exc:
        raise ApiError(TEMPORARILY_UNAVAILABLE, {"Retry-After": RETRY_AFTER_SECONDS}) from exc
    return HealthResponse()
