"""Operational endpoints (public)."""

from fastapi import APIRouter

from findback_contracts.ops import HealthResponse

router = APIRouter(tags=["ops"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe. It returns no configuration or dependency details."""
    return HealthResponse()
