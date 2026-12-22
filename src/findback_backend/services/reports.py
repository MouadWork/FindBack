"""Report service (architecture section 7.3): create only, as the original ``createReport``.

The reported item or chat is not checked for existence (decision P3-5).
"""

from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.domain.actor import Actor
from findback_backend.domain.clock import Clock
from findback_backend.domain.models import Report
from findback_backend.policies.reports import can_create_report
from findback_backend.repositories.firestore_client import run_transaction
from findback_backend.repositories.idempotency import IdempotencyRepository
from findback_backend.repositories.reports import ReportRepository
from findback_backend.services import idempotency
from findback_backend.services.errors import check
from findback_backend.services.idempotency import IdempotencyService, Idempotent
from findback_contracts.common import CreatedResponse
from findback_contracts.reports import ReportCreateRequest

OPERATION_CREATE = "reports.create"


class ReportService:
    def __init__(self, client: firestore.Client, clock: Clock) -> None:
        self._client = client
        self._clock = clock
        self._reports = ReportRepository(client)
        self._idempotency = IdempotencyService(IdempotencyRepository(client))

    def create(
        self, actor: Actor, request: ReportCreateRequest, idempotency_key: str | None
    ) -> Idempotent[CreatedResponse]:
        """``POST /reports``."""
        scope = idempotency.scope(actor, OPERATION_CREATE, idempotency_key, request, {})
        now = self._clock.now_ms()
        report = Report(
            id=self._reports.new_id(),
            reporter_uid=actor.uid,
            target_type=request.target_type,
            target_id=request.target_id,
            reason=request.reason,
            created_at=now,
        )
        check(can_create_report(actor, report))

        def work(tx: Transaction) -> Idempotent[CreatedResponse]:
            started = self._idempotency.begin(tx, scope, now, CreatedResponse)
            if isinstance(started, Idempotent):
                return started
            self._reports.create(tx, report)
            result = Idempotent(CreatedResponse(id=report.id), status_code=201)
            return self._idempotency.finish(tx, started, now, result, report.id)

        return run_transaction(self._client, work)
