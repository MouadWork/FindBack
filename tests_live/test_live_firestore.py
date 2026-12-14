# ruff: noqa: S101 (assert is how pytest tests are written; see pyproject.toml for tests/)
"""L8: a logout ticket is single-use in real Firestore, also under concurrent requests.

Creates two ``authTickets`` records and no user. Needs ``FINDBACK_LIVE_ALLOW_WRITES=1``.

Nothing is sent twice, and cleanup starts only when no write can be outstanding: every
attempt has ended (the app gives each write 10 s), and after any failure
``SETTLE_SECONDS`` (15 s) more have passed, because a write that timed out here may still
be carried out by the server. Known limit: a write that arrives even later than that is
missed. One harmless record of this run would then remain; its ID stays in the ledger file.
"""

import secrets
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from google.api_core.exceptions import GoogleAPICallError
from tests_live._guard import Call
from tests_live._live_run import LiveRun, late_writes_settled, live_settings

from findback_backend.api.container import ServiceContainer
from findback_backend.auth.logout_tickets import LOGOUT_TICKET_TTL_SECONDS
from findback_backend.security.hashing import sha256_hex

ATTEMPTS = 5


@pytest.fixture(scope="module")
def services(run: LiveRun) -> Iterator[ServiceContainer]:
    container = ServiceContainer(live_settings())
    try:
        # Connects and gets the access token before anything is written. Without retries
        # the guard sends nothing while a token request is open, so the concurrent
        # attempts must find one ready.
        with run.allow({Call.TOKEN: 1, Call.READY_PROBE: 1}, retries=False):
            container.ping()
        yield container
    finally:
        container.close()


class AttemptTimedOutError(Exception):
    """A concurrent attempt got no answer in time. Only this name is reported."""


def _plan_ticket(run: LiveRun) -> tuple[str, str]:
    """A raw ticket ID and the document ID it will get, recorded before the write."""
    token_id = secrets.token_urlsafe(24)
    document_id = sha256_hex(token_id)
    run.ledger.plan("document", document_id)
    return token_id, document_id


def test_l8_ticket_is_consumed_once(run: LiveRun, services: ServiceContainer) -> None:
    token_id, document_id = _plan_ticket(run)
    uid = run.ledger.uid("ticket")
    expires_at = int(time.time()) + LOGOUT_TICKET_TTL_SECONDS
    # The token is for the suite's own connection, which reads the record back.
    limits = {Call.TOKEN: 1, Call.CREATE_DOCUMENT: 2, Call.READ_DOCUMENT: 1}
    with late_writes_settled(), run.allow(limits, retries=False):
        assert services.auth_tickets.consume(token_id, uid, expires_at) is True
        run.ledger.created("document", document_id)
        assert services.auth_tickets.consume(token_id, uid, expires_at) is False
        stored = run.tickets.read(document_id)
    assert stored is not None
    data, _version = stored
    assert set(data) == {"uid", "expiresAt", "consumedAt"}
    assert data["uid"] == uid
    assert int(data["expiresAt"].timestamp()) == expires_at
    assert token_id not in repr(data)


def test_l8_concurrent_attempts_have_one_winner(run: LiveRun, services: ServiceContainer) -> None:
    token_id, document_id = _plan_ticket(run)
    uid = run.ledger.uid("race")
    expires_at = int(time.time()) + LOGOUT_TICKET_TTL_SECONDS
    start = threading.Barrier(ATTEMPTS)

    def attempt(_number: int) -> bool | str:
        start.wait(timeout=10)
        try:
            return services.auth_tickets.consume(token_id, uid, expires_at)
        except GoogleAPICallError as exc:
            return type(exc).__name__

    limits = {Call.CREATE_DOCUMENT: ATTEMPTS}
    with late_writes_settled():
        # Leaving the pool waits for every attempt, also after a failed one.
        with run.allow(limits, retries=False), ThreadPoolExecutor(ATTEMPTS) as pool:
            results = list(pool.map(attempt, range(ATTEMPTS)))
        if True in results:
            run.ledger.created("document", document_id)
        if "DeadlineExceeded" in results:
            raise AttemptTimedOutError
        assert results.count(True) == 1  # more than one would be a security failure
        assert results.count(False) == ATTEMPTS - 1  # an error is safe, but a finding
