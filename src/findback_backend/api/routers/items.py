"""Items and their secrets (architecture section 7.1). Business rules live in the services."""

from typing import Annotated

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, IdempotencyKey, ServicesDep
from findback_backend.api.rate_limit import WRITE_LIMITED
from findback_backend.api.responses import idempotent_response
from findback_contracts.common import CreatedResponse
from findback_contracts.items import (
    ItemCreateRequest,
    ItemListResponse,
    ItemPublic,
    ItemUpdateRequest,
)
from findback_contracts.search import ItemSearchFilters
from findback_contracts.secrets import ItemSecretUpdateRequest, ItemSecretView

router = APIRouter(tags=["items"], route_class=ApiRoute)


@router.get("/items", response_model=ItemListResponse)
def list_items(
    filters: Annotated[ItemSearchFilters, Query()], services: ServicesDep
) -> ItemListResponse:
    """Public: the 100 newest items, filtered as in the original."""
    return services.search.list_items(filters)


@router.get("/items/{item_id}", response_model=ItemPublic)
def get_item(item_id: str, services: ServicesDep) -> ItemPublic:
    """Public: public fields only (never ``ownerUid``)."""
    return services.items.get(None, item_id)


@router.post("/items", status_code=201, response_model=CreatedResponse, dependencies=WRITE_LIMITED)
def create_item(
    request: ItemCreateRequest,
    actor: CurrentActor,
    services: ServicesDep,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    return idempotent_response(services.items.create(actor, request, idempotency_key))


@router.put("/items/{item_id}", response_model=ItemPublic, dependencies=WRITE_LIMITED)
def replace_item(
    item_id: str, request: ItemUpdateRequest, actor: CurrentActor, services: ServicesDep
) -> ItemPublic:
    return services.items.replace(actor, item_id, request)


@router.delete("/items/{item_id}", status_code=204, dependencies=WRITE_LIMITED)
def delete_item(item_id: str, actor: CurrentActor, services: ServicesDep) -> Response:
    services.items.delete(actor, item_id)
    return Response(status_code=204)


@router.get("/items/{item_id}/secret", response_model=ItemSecretView)
def get_secret(item_id: str, actor: CurrentActor, services: ServicesDep) -> ItemSecretView:
    return services.items.get_secret(actor, item_id)


@router.put("/items/{item_id}/secret", response_model=ItemSecretView, dependencies=WRITE_LIMITED)
def put_secret(
    item_id: str, request: ItemSecretUpdateRequest, actor: CurrentActor, services: ServicesDep
) -> ItemSecretView:
    return services.items.put_secret(actor, item_id, request)
