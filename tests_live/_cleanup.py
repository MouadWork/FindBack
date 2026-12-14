"""Deletes what a live run created, and nothing else.

Each run cleans up after itself. If it couldn't (a crash, an outage), its ledger still
names what may be left, and this command finishes the job with the same gate and guards:

    python -m tests_live._cleanup

It needs the same variables as a run that writes. Records are deleted one by one, by the
exact ID in the ledger, and each is then confirmed gone. Nothing is listed or searched
for. Exit code 0 means every ledger is clean.
"""

import os
import sys
import time
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import firebase_admin
from firebase_admin import auth as firebase_auth
from google.cloud import firestore
from tests_live._gate import (
    ALLOW_WRITES,
    VERIFICATION_PROJECT,
    LiveSuiteRefusedError,
    allow_verification_checks,
    load_live_config,
)
from tests_live._guard import Call, LiveGuards, Scope
from tests_live._ledger import Ledger, LedgerError, pending_ledgers

REPO_ROOT = Path(__file__).resolve().parents[1]
TIMEOUT_SECONDS = 10.0
# A request that timed out may still be carried out by the server a moment later, so a
# record that was never confirmed is looked for twice.
SETTLE_SECONDS = 15.0


class CleanupError(Exception):
    """A record couldn't be removed safely. The message is a fixed label."""


class Users(Protocol):
    def exists(self, uid: str) -> bool: ...
    def delete(self, uid: str) -> None: ...
    def close(self) -> None: ...


class Tickets(Protocol):
    def read(self, document_id: str) -> tuple[dict[str, Any], Any] | None: ...
    def delete(self, document_id: str, version: Any) -> None: ...
    def close(self) -> None: ...


class LiveUsers:
    """The suite's own firebase-admin connection, separate from the app code under test."""

    def __init__(self) -> None:
        self._app = firebase_admin.initialize_app(  # type: ignore[no-untyped-call]
            options={"projectId": VERIFICATION_PROJECT, "httpTimeout": TIMEOUT_SECONDS},
            name=f"findback-live-{uuid.uuid4().hex}",
        )

    def exists(self, uid: str) -> bool:
        try:
            firebase_auth.get_user(uid, app=self._app)  # type: ignore[no-untyped-call]
        except firebase_auth.UserNotFoundError:
            return False
        return True

    def delete(self, uid: str) -> None:
        firebase_auth.delete_user(uid, app=self._app)  # type: ignore[no-untyped-call]

    def disable(self, uid: str) -> None:
        firebase_auth.update_user(uid, disabled=True, app=self._app)  # type: ignore[no-untyped-call]

    def custom_token(self, uid: str) -> str:
        """Signed locally with the key file; no request is made."""
        token: bytes = firebase_auth.create_custom_token(uid, app=self._app)  # type: ignore[no-untyped-call]
        return token.decode("ascii")

    def close(self) -> None:
        firebase_admin.delete_app(self._app)  # type: ignore[no-untyped-call]


class LiveTickets:
    """The suite's own Firestore connection."""

    def __init__(self) -> None:
        self._client = firestore.Client(project=VERIFICATION_PROJECT)

    def read(self, document_id: str) -> tuple[dict[str, Any], Any] | None:
        snapshot = self._reference(document_id).get(retry=None, timeout=TIMEOUT_SECONDS)
        data = snapshot.to_dict()
        return None if data is None else (data, snapshot.update_time)

    def delete(self, document_id: str, version: datetime) -> None:
        option = self._client.write_option(last_update_time=version)
        self._reference(document_id).delete(option=option, retry=None, timeout=TIMEOUT_SECONDS)

    def close(self) -> None:
        self._client.close()  # type: ignore[no-untyped-call]

    def _reference(self, document_id: str) -> Any:
        return self._client.collection("authTickets").document(document_id)


def _clean_user(ledger: Ledger, uid: str, users: Users, sleep: Callable[[float], None]) -> None:
    found = users.exists(uid)
    if not found and not ledger.was_created("user", uid):
        sleep(SETTLE_SECONDS)
        found = users.exists(uid)
    if found:
        users.delete(uid)
        if users.exists(uid):
            raise CleanupError("still there after deletion")
    ledger.clean("user", uid)


def _clean_ticket(
    ledger: Ledger, document_id: str, tickets: Tickets, sleep: Callable[[float], None]
) -> None:
    found = tickets.read(document_id)
    if found is None and not ledger.was_created("document", document_id):
        sleep(SETTLE_SECONDS)
        found = tickets.read(document_id)
    if found is not None:
        data, version = found
        if not str(data.get("uid")).startswith(ledger.uid_prefix):
            raise CleanupError("belongs to someone else; not deleted")
        tickets.delete(document_id, version)
        if tickets.read(document_id) is not None:
            raise CleanupError("still there after deletion")
    ledger.clean("document", document_id)


def _label(exc: Exception) -> str:
    # Other exceptions may quote a request or an answer, so only their type is shown.
    return str(exc) if isinstance(exc, CleanupError) else type(exc).__name__


def _clean_each[T: (Users, Tickets)](
    collection: str,
    pending: tuple[str, ...],
    opener: Callable[[], T],
    clean: Callable[[str, T], None],
    next_record: Callable[[], None],
) -> list[str]:
    """One line per record left behind. A failure never stops the next record."""
    if not pending:
        return []
    try:
        connection = opener()
    except Exception as exc:
        return [f"{collection}/{record_id}: {_label(exc)}" for record_id in pending]
    problems: list[str] = []
    try:
        for record_id in pending:
            next_record()
            try:
                clean(record_id, connection)
            except Exception as exc:
                problems.append(f"{collection}/{record_id}: {_label(exc)}")
    finally:
        connection.close()
    return problems


def clean_records(
    ledger: Ledger,
    open_users: Callable[[], Users],
    open_tickets: Callable[[], Tickets],
    sleep: Callable[[float], None] = time.sleep,
    next_record: Callable[[], None] = lambda: None,
) -> list[str]:
    """Clean every pending record, each on its own; returns what is left behind.

    Whatever failed stays pending in the ledger for the cleanup command.
    """
    return _clean_each(
        "users",
        ledger.pending("user"),
        open_users,
        lambda uid, users: _clean_user(ledger, uid, users, sleep),
        next_record,
    ) + _clean_each(
        "authTickets",
        ledger.pending("document"),
        open_tickets,
        lambda document_id, tickets: _clean_ticket(ledger, document_id, tickets, sleep),
        next_record,
    )


def cleanup_scope(ledger: Ledger) -> Scope:
    """Nothing but looking up, reading and deleting this ledger's pending records.

    Nothing is sent twice: whatever fails stays in the ledger for the cleanup command.
    """
    users, documents = ledger.pending("user"), ledger.pending("document")
    return Scope(
        {
            Call.TOKEN: 2,
            Call.LOOKUP: 3 * len(users),
            Call.DELETE: len(users),
            Call.READ_DOCUMENT: 3 * len(documents),
            Call.DELETE_DOCUMENT: len(documents),
        },
        users=lambda: users,
        documents=lambda: documents,
        retries=False,
    )


def clean_ledger(ledger: Ledger, guards: LiveGuards) -> tuple[list[str], Scope]:
    """Clean one ledger over new connections, inside its own scope."""
    with guards.allow(cleanup_scope(ledger)) as scope:
        problems = clean_records(ledger, LiveUsers, LiveTickets, next_record=scope.next_record)
        return problems, scope


def main(environ: Mapping[str, str] = os.environ) -> int:
    try:
        config = allow_verification_checks(
            load_live_config(environ, REPO_ROOT, proxies=urllib.request.getproxies()),
            environ,
            REPO_ROOT,
        )
        if config.ledger_dir is None:
            raise LiveSuiteRefusedError(f"live suite refused: cleanup needs {ALLOW_WRITES}=1")
        ledgers = pending_ledgers(config.ledger_dir)
    except (LiveSuiteRefusedError, LedgerError) as exc:
        print(exc)
        return 2
    if not ledgers:
        print("Nothing to clean: every ledger is clean.")
        return 0
    guards = LiveGuards()
    left = 0
    try:
        guards.install()
        guards.use_key_file(config.key_file)
        for ledger in ledgers:
            problems, _scope = clean_ledger(ledger, guards)
            left += len(problems)
            print(f"{ledger.path.name}: {'NOT CLEAN' if problems else 'clean'}")
            for problem in problems:
                print(f"  {problem}")
    finally:
        guards.uninstall()
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
