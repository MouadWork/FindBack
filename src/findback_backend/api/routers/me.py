"""The signed-in user: ``GET /me`` and ``GET /me/items``."""

from fastapi import APIRouter

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_contracts.auth import MeResponse
from findback_contracts.items import ItemListResponse

router = APIRouter(tags=["me"], route_class=ApiRoute)


@router.get("/me", response_model=MeResponse)
def me(actor: CurrentActor) -> MeResponse:
    return MeResponse(uid=actor.uid, display_name=actor.display_name)


@router.get("/me/items", response_model=ItemListResponse)
def my_items(actor: CurrentActor, services: ServicesDep) -> ItemListResponse:
    return services.items.list_own(actor)
