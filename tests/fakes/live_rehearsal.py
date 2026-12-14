"""Runs the real live suite, or its cleanup command, against ``FakeGoogle`` (offline).

    python -m tests.fakes.live_rehearsal <folder> <faults> suite|cleanup [pytest args]

Started only by ``tests/architecture/test_live_rehearsal.py``, in its own process. The
normal suite's network guard is installed first and stays on, and every connection that
isn't loopback is refused, so a mistake here can't reach Google.
"""

import json
import socket
import sys
from pathlib import Path
from typing import Any

import pytest

from tests import _network_guard
from tests.fakes.google_cloud import FakeGoogle, replace_network

LOOPBACK = frozenset({"127.0.0.1", "::1"})


def _loopback_only() -> None:
    _network_guard.install()
    for name in ("connect", "connect_ex"):
        original = getattr(socket.socket, name)

        def connect(sock: Any, address: Any, *, _original: Any = original) -> Any:
            if not isinstance(address, tuple) or address[0] not in LOOPBACK:
                raise AssertionError("the rehearsal left this computer")
            return _original(sock, address)

        setattr(socket.socket, name, connect)


def _accept_any_token() -> None:
    """What a broken token check would do: believe every claim, whatever the signature."""
    from firebase_admin import _token_gen
    from google.auth import jwt

    def verify(_self: object, token: str, *_args: object, **_kwargs: object) -> dict[str, Any]:
        claims = dict(jwt.decode(token, verify=False))  # type: ignore[no-untyped-call]
        return claims | {"uid": claims["sub"]}

    setattr(_token_gen._JWTVerifier, "verify", verify)  # noqa: B010 (untyped)


def main(folder: Path, faults: str, command: str, args: list[str]) -> int:
    _loopback_only()
    fake = FakeGoogle(folder / "google.json", frozenset(filter(None, faults.split(","))))
    stop = replace_network(fake, setattr)
    # Imported after the network is replaced.
    from tests_live import _cleanup

    _cleanup.SETTLE_SECONDS = 0.01
    if "late-call-" in faults:
        # The real 10 s and 15 s, shortened in proportion to the stand-in's delays.
        from findback_backend.repositories import auth_tickets

        auth_tickets.WRITE_TIMEOUT_SECONDS = 1.0
        _cleanup.SETTLE_SECONDS = 3.0
    if "forgery-accepted" in faults.split(","):
        _accept_any_token()
    try:
        if command == "cleanup":
            return _cleanup.main()
        return int(pytest.main(["tests_live", *args]))
    finally:
        fake.wait_until_idle()
        observed = {
            "channel_retries": fake.channel_retries,
            "created": fake.created,
            "overlaps": fake.overlaps,
        }
        (folder / "firestore.json").write_text(json.dumps(observed), encoding="ascii")
        (folder / "calls.json").write_text(json.dumps(fake.calls), encoding="ascii")
        (folder / "retries.json").write_text(json.dumps(fake.http_retries), encoding="ascii")
        stop()


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:]))
