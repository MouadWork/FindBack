"""The test-suite network guard blocks external access before it happens."""

import socket

import pytest
from pytest_socket import SocketConnectBlockedError

from tests._network_guard import NetworkAccessBlockedError, is_installed

# TEST-NET-3 (RFC 5737): reserved for documentation, never routed.
EXTERNAL_ADDRESS = ("203.0.113.10", 443)


def test_guard_is_installed_for_the_whole_session() -> None:
    assert is_installed()


def test_connection_to_external_address_is_blocked() -> None:
    # pytest-socket 0.8.1 closes the socket, then raises SocketConnectBlockedError, whose
    # constructor first emits a UserWarning. The suite turns warnings into errors, so the
    # warning is recorded here explicitly; both the warning and the error must occur.
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.warns(UserWarning, match=r'socket\.connect\(\) with host "203\.0\.113\.10"'),
        pytest.raises(SocketConnectBlockedError),
    ):
        sock.connect(EXTERNAL_ADDRESS)


@pytest.mark.parametrize(
    "host",
    ["example.com", "firestore.googleapis.com", "generativelanguage.googleapis.com", "pypi.org"],
)
def test_external_name_resolution_is_blocked(host: str) -> None:
    with pytest.raises(NetworkAccessBlockedError):
        socket.getaddrinfo(host, 443)
    with pytest.raises(NetworkAccessBlockedError):
        socket.gethostbyname(host)


def test_loopback_name_resolution_is_allowed() -> None:
    assert socket.getaddrinfo("127.0.0.1", 8080)
