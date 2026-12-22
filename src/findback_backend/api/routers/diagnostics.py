"""``GET /diagnostics``: development diagnostics (decision D9).

Mounted in dev and test only (the router registry), so the route does not exist in
production. Requires sign-in like every non-public route. Status labels only.
"""

from fastapi import APIRouter

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_contracts.ops import DiagnosticsResponse

router = APIRouter(tags=["diagnostics"], route_class=ApiRoute)


@router.get("/diagnostics", response_model=DiagnosticsResponse)
def diagnostics(actor: CurrentActor, services: ServicesDep) -> DiagnosticsResponse:
    """A plain function: FastAPI runs it in a worker thread, as the Firestore read blocks."""
    del actor  # signed-in users only; the report is the same for everyone
    return services.diagnostics.report()
