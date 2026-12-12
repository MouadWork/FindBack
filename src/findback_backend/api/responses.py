"""Turning service results into HTTP responses."""

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from findback_backend.services.idempotency import Idempotent

REPLAYED_HEADER = "Idempotent-Replayed"


def idempotent_response[R: BaseModel](result: Idempotent[R]) -> JSONResponse:
    """The stored or new response, with ``Idempotent-Replayed: true`` on a replay (7.4)."""
    headers = {REPLAYED_HEADER: "true"} if result.replayed else None
    return JSONResponse(
        result.response.model_dump(mode="json"), status_code=result.status_code, headers=headers
    )
