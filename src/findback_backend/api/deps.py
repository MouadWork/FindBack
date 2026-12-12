"""Request dependencies: the signed-in actor, the services and the idempotency key."""

from typing import Annotated

from fastapi import Depends, Header, Request

from findback_backend.api.actor import CurrentActor, require_actor
from findback_backend.api.container import Services

__all__ = ["CurrentActor", "IdempotencyKey", "ServicesDep", "get_services", "require_actor"]

IDEMPOTENCY_HEADER = "Idempotency-Key"


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]

# Checked by the services (section 7.4): missing or invalid -> 400 idempotency_key_required.
IdempotencyKey = Annotated[str | None, Header(alias=IDEMPOTENCY_HEADER)]
