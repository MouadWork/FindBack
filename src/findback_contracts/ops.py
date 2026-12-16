"""Contracts for operational endpoints."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from findback_contracts.common import ReadModel
from findback_contracts.enums import DetectorStatus, FirestoreStatus, ProviderStatus


class HealthResponse(BaseModel):
    """Liveness response. It reveals nothing about configuration or dependencies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ok"] = "ok"


class DiagnosticsResponse(ReadModel):
    """``GET /diagnostics`` (dev and test only, decision D9; sign-in required).

    Status labels only: never a key, project ID, host, model name, environment value or
    error message.
    """

    backend: Literal["ok"] = "ok"
    firestore: FirestoreStatus
    local_ai: ProviderStatus
    cloud_ai: ProviderStatus
    detection: DetectorStatus
