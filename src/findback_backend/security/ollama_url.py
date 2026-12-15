"""Where Ollama may live (architecture section 8.1).

Loopback always; a private network address only when explicitly allowed; anything else
never. Used when the settings are checked and again by the provider itself.
"""

import ipaddress
from typing import Final
from urllib.parse import urlsplit

LOOPBACK_HOST_NAMES: Final = frozenset({"localhost", "127.0.0.1", "::1"})
# Deliberately not ``is_private``: that also covers link-local addresses (including the
# cloud metadata service at 169.254.169.254) and other special ranges.
PRIVATE_NETWORKS: Final = tuple(
    ipaddress.ip_network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)


def is_loopback_host(host: str) -> bool:
    if host.lower() in LOOPBACK_HOST_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def ollama_url_problem(url: str, *, allow_private_network: bool) -> str | None:
    """Why ``url`` is refused, or None. The URL itself is never repeated: it may hold a login."""
    try:
        parsed = urlsplit(url)
        _ = parsed.port  # raises if it is not a valid port
    except ValueError:
        return "Ollama URL must be an absolute http(s) URL"
    host = parsed.hostname
    if parsed.scheme not in {"http", "https"} or not host:
        return "Ollama URL must be an absolute http(s) URL"
    if "@" in parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        return "Ollama URL must be scheme://host[:port] only"
    if is_loopback_host(host):
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return (
            "Ollama URL must be a loopback address, or a private IP address when "
            "FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK=true (host names are not accepted)"
        )
    if not any(address in network for network in PRIVATE_NETWORKS):
        return "Ollama must never be reached over a public address or a special-purpose one"
    if not allow_private_network:
        return "Ollama on a private network requires FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK=true"
    return None
