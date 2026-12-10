"""Name-resolution guard for the test suite (layer 2 of the network guard).

pytest-socket (layer 1) blocks connections to non-loopback addresses, but a DNS
lookup would still happen before the connection is refused. This guard makes any
lookup of a non-loopback name fail immediately.
"""

import socket
from collections.abc import Callable
from typing import Any

LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
GUARDED_RESOLVERS = ("getaddrinfo", "gethostbyname", "gethostbyname_ex")

_originals: dict[str, Callable[..., Any]] = {}


class NetworkAccessBlockedError(RuntimeError):
    """A test tried to resolve a non-loopback host name."""


def _host_name(host: object) -> str | None:
    if host is None:
        return None
    if isinstance(host, bytes):
        return host.decode("ascii", errors="replace")
    return str(host)


def _guarded(original: Callable[..., Any]) -> Callable[..., Any]:
    def guarded(host: object, *args: Any, **kwargs: Any) -> Any:
        name = _host_name(host)
        if name is not None and name.lower() not in LOOPBACK_NAMES:
            raise NetworkAccessBlockedError(f"tests may not resolve host {name!r}")
        return original(host, *args, **kwargs)

    return guarded


def install() -> None:
    if _originals:
        return
    for name in GUARDED_RESOLVERS:
        original = getattr(socket, name)
        _originals[name] = original
        setattr(socket, name, _guarded(original))


def uninstall() -> None:
    for name, original in _originals.items():
        setattr(socket, name, original)
    _originals.clear()


def is_installed() -> bool:
    return bool(_originals)
