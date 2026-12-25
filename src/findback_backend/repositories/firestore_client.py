"""The Firestore client, document ID checks and the transaction runner.

Safety rules (architecture sections 4 and 7.2):

* ``dev`` and ``test`` only ever talk to the local emulator: the emulator host must
  be a loopback address, the process environment must point the client at that same
  host, and the project ID must start with ``demo-``. Credentials are anonymous.
  These checks run before any connection, because gRPC opens its sockets outside
  Python and the test network guard can't see them.
* ``prod`` and ``preview`` (a real project) refuse to start if an emulator variable is
  present, and use the server's default credentials.

Transactions: Firestore may run the work function several times when transactions
collide, so it must only read, decide and buffer writes. Generated IDs and
timestamps are made once, before the transaction starts.
"""

import os
import secrets
import string
from collections.abc import Callable
from typing import cast

from google.api_core.exceptions import Aborted, AlreadyExists
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore
from google.cloud.firestore_v1.transaction import Transaction

from findback_backend.security.ollama_url import is_loopback_host
from findback_backend.settings import (
    DEMO_PROJECT_PREFIX,
    EMULATOR_PROFILES,
    FIRESTORE_EMULATOR_VAR,
    Settings,
    _split_host_port,
)

MAX_DOCUMENT_ID_BYTES = 1500
AUTO_ID_LENGTH = 20
_AUTO_ID_ALPHABET = string.ascii_letters + string.digits

type ClientFactory = Callable[..., firestore.Client]


class FirestoreConfigError(RuntimeError):
    """The Firestore client would not be safe to create with this configuration."""


class DocumentExistsError(RuntimeError):
    """A create-only write found its document already stored when committing."""


class TransactionContentionError(RuntimeError):
    """Concurrent requests kept aborting this transaction; nothing was written.

    Safe to retry: with the same idempotency key, a retry replays the stored result
    if another request already completed it.
    """


def build_client(
    settings: Settings, *, factory: ClientFactory = firestore.Client
) -> firestore.Client:
    """Create the one Firestore client for this process, refusing unsafe setups."""
    env_host = os.environ.get(FIRESTORE_EMULATOR_VAR)
    if settings.env in EMULATOR_PROFILES:
        host = settings.firestore_emulator_host
        if not host or env_host != host:
            raise FirestoreConfigError(
                f"{settings.env} needs {FIRESTORE_EMULATOR_VAR} set to the configured emulator"
            )
        hostname, _port = _split_host_port(host)
        if not is_loopback_host(hostname):
            raise FirestoreConfigError("the Firestore emulator must be on a loopback address")
        if not settings.firebase_project_id.startswith(DEMO_PROJECT_PREFIX):
            raise FirestoreConfigError(f"{settings.env} needs a '{DEMO_PROJECT_PREFIX}*' project")
        # AnonymousCredentials has no type annotations in google-auth.
        credentials = AnonymousCredentials()  # type: ignore[no-untyped-call]
        return factory(project=settings.firebase_project_id, credentials=credentials)
    if env_host:
        raise FirestoreConfigError(f"{settings.env} must not have {FIRESTORE_EMULATOR_VAR} set")
    return factory(project=settings.firebase_project_id)


def new_document_id() -> str:
    """A random 20-character ID like Firestore's own auto IDs.

    Made locally, before a transaction starts, so a retried transaction reuses it.
    """
    return "".join(secrets.choice(_AUTO_ID_ALPHABET) for _ in range(AUTO_ID_LENGTH))


def is_valid_document_id(value: str) -> bool:
    """True if ``value`` can only ever name one document directly in a collection.

    A ``/`` would address a different path, so IDs taken from a URL are checked
    before any document reference is built.
    """
    return (
        bool(value)
        and "/" not in value
        and value not in {".", ".."}
        and not (value.startswith("__") and value.endswith("__"))
        and len(value.encode("utf-8")) <= MAX_DOCUMENT_ID_BYTES
    )


type ErrorFactory = Callable[[], Exception]


def run_transaction[T](
    client: firestore.Client,
    work: Callable[[Transaction], T],
    *,
    on_already_exists: ErrorFactory | None = None,
    read_only: bool = False,
) -> T:
    """Run ``work`` in a Firestore transaction, retried by the SDK on contention.

    With ``read_only=True`` the transaction takes no locks and cannot write; every
    read inside it sees the same consistent snapshot of the database.

    Any exception raised by ``work`` rolls the transaction back and is re-raised;
    nothing is written unless the commit succeeds.

    A create-only write can also fail at commit because a concurrent request created
    the same document first (for example two requests with the same idempotency key,
    or two claims on the same item). ``work`` is then run once more in a fresh
    transaction: it re-reads the now committed state, so it replays the stored
    response or is refused by its policy. If the create still fails, a new error from
    ``on_already_exists`` is raised (``DocumentExistsError`` by default). A factory is
    used so that every request gets its own exception and traceback.

    Contention becomes ``TransactionContentionError`` in both forms the SDK reports
    it: an ``Aborted`` raised directly (by a read inside ``work``, which the SDK does
    not retry) and the ``ValueError`` the SDK raises after its commit retries run
    out. In both cases the transaction was rolled back, so nothing was written. Any
    other error is re-raised unchanged.

    ``work`` must be safe to run more than once: IDs and timestamps are made before
    calling this function.
    """

    @firestore.transactional
    def _run(transaction: Transaction) -> T:
        return work(transaction)

    for _attempt in range(2):
        try:
            return cast("T", _run(client.transaction(read_only=read_only)))
        except AlreadyExists:
            continue
        except Aborted as exc:
            raise TransactionContentionError("transaction aborted by contention") from exc
        except ValueError as exc:
            # The SDK reports exhausted commit retries as ValueError caused by Aborted.
            if isinstance(exc.__cause__, Aborted):
                raise TransactionContentionError("transaction kept aborting") from exc
            raise
    if on_already_exists is not None:
        raise on_already_exists()
    raise DocumentExistsError("document already exists")
