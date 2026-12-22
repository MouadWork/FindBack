"""What a live run is about to create, on disk before it is created.

One JSON Lines file per run, ``live6b-<run>.jsonl``, outside the repository. An entry is
flushed to disk before the request that creates the record, so after a crash the file
names everything that may exist. It holds user IDs and ``authTickets`` document IDs
(hashes) only: never a token, a cookie or a raw ticket ID.

An entry is *pending* until cleanup has confirmed that the record is gone.
"""

import json
import os
import re
import secrets
from pathlib import Path
from typing import Literal

from tests_live._gate import VERIFICATION_PROJECT

type Kind = Literal["user", "document"]

PREFIX = "live6b"
EVENTS = frozenset({"planned", "created", "clean"})
_RUN = re.compile(r"[0-9a-f]{12}")
_SCENARIO = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_HASH = re.compile(r"[0-9a-f]{64}")


class LedgerError(Exception):
    """The ledger can't be trusted or used; nothing may be created or deleted from it."""


class Ledger:
    def __init__(self, path: Path, run: str) -> None:
        self.path = path
        self.run = run
        self._state: dict[tuple[Kind, str], str] = {}

    # --- opening --------------------------------------------------------------------

    @classmethod
    def create(cls, folder: Path) -> "Ledger":
        run = secrets.token_hex(6)
        ledger = cls(folder / f"{PREFIX}-{run}.jsonl", run)
        ledger.path.touch(exist_ok=False)
        ledger._append({"run": run, "project": VERIFICATION_PROJECT})
        return ledger

    @classmethod
    def load(cls, path: Path) -> "Ledger":
        """Read a ledger back. A torn last line is dropped: its record was never created,
        because creation only starts after the whole line is on disk."""
        run = path.stem.removeprefix(f"{PREFIX}-")
        if not _RUN.fullmatch(run):
            raise LedgerError(f"{path.name}: unexpected file name")
        ledger = cls(path, run)
        raw = path.read_bytes()
        complete = raw[: raw.rfind(b"\n") + 1]
        if not complete:
            return ledger  # stopped before recording, and so before creating, anything
        try:
            header, *entries = [json.loads(line) for line in complete.decode("ascii").splitlines()]
            if header != {"run": run, "project": VERIFICATION_PROJECT}:
                raise LedgerError(f"{path.name}: another run or project")
            for entry in entries:
                kind, record_id, event = entry["kind"], entry["id"], entry["event"]
                if len(entry) != 3 or event not in EVENTS:
                    raise LedgerError(f"{path.name}: unexpected entry")
                ledger._check(kind, record_id)
                ledger._state[(kind, record_id)] = event
        except (ValueError, KeyError, TypeError):
            raise LedgerError(f"{path.name}: damaged") from None
        if len(complete) != len(raw):
            with path.open("r+b") as file:
                file.truncate(len(complete))
        return ledger

    # --- recording ------------------------------------------------------------------

    @property
    def uid_prefix(self) -> str:
        return f"{PREFIX}-{self.run}-"

    def uid(self, scenario: str) -> str:
        if not _SCENARIO.fullmatch(scenario):
            raise LedgerError("a scenario is lowercase words joined by hyphens")
        return f"{self.uid_prefix}{scenario}"

    def plan(self, kind: Kind, record_id: str) -> None:
        """Call this before creating the record."""
        if (kind, record_id) in self._state:
            raise LedgerError("already recorded in this run")
        self._record(kind, record_id, "planned")

    def created(self, kind: Kind, record_id: str) -> None:
        self._known(kind, record_id)
        self._record(kind, record_id, "created")

    def clean(self, kind: Kind, record_id: str) -> None:
        """The record is confirmed gone."""
        self._known(kind, record_id)
        self._record(kind, record_id, "clean")

    # --- reading --------------------------------------------------------------------

    def ids(self, kind: Kind) -> frozenset[str]:
        return frozenset(record_id for k, record_id in self._state if k == kind)

    def pending(self, kind: Kind) -> tuple[str, ...]:
        return tuple(
            record_id
            for (k, record_id), event in self._state.items()
            if k == kind and event != "clean"
        )

    def was_created(self, kind: Kind, record_id: str) -> bool:
        return self._state.get((kind, record_id)) == "created"

    @property
    def is_clean(self) -> bool:
        return all(event == "clean" for event in self._state.values())

    # --- internals ------------------------------------------------------------------

    def _known(self, kind: Kind, record_id: str) -> None:
        if (kind, record_id) not in self._state:
            raise LedgerError("not recorded in this run")

    def _check(self, kind: Kind, record_id: str) -> None:
        if kind == "user":
            scenario = record_id.removeprefix(self.uid_prefix)
            valid = record_id.startswith(self.uid_prefix) and bool(_SCENARIO.fullmatch(scenario))
        else:
            valid = kind == "document" and bool(_HASH.fullmatch(record_id))
        if not valid:
            raise LedgerError("not an ID of this run")

    def _record(self, kind: Kind, record_id: str, event: str) -> None:
        self._check(kind, record_id)
        self._append({"kind": kind, "id": record_id, "event": event})
        self._state[(kind, record_id)] = event

    def _append(self, entry: dict[str, str]) -> None:
        with self.path.open("ab") as file:
            file.write(json.dumps(entry).encode("ascii") + b"\n")
            file.flush()
            os.fsync(file.fileno())


def pending_ledgers(folder: Path) -> list[Ledger]:
    """Every ledger with something left to clean. A damaged ledger raises."""
    ledgers = [Ledger.load(path) for path in sorted(folder.glob(f"{PREFIX}-*.jsonl"))]
    return [ledger for ledger in ledgers if not ledger.is_clean]
