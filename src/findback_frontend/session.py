"""The signed-in session, as the backend defines it.

The session cookie is set by the backend (HttpOnly, path ``/``) on the same host, so
the browser also sends it to Streamlit. Its name depends on the environment
(``FrontendConfig.session_cookie``). In production the backend and Streamlit must be
served from one host (behind one reverse proxy): a ``__Host-`` cookie never reaches
another host. Streamlit forwards it as a bearer token and never decides anything from
it: the backend verifies every call. ``session_state`` is never used for authorization
(architecture section 5.5).
"""

from collections.abc import Callable
from typing import Final
from urllib.parse import urlsplit

import httpx
import streamlit as st

from findback_frontend.api_client import FindBackApi
from findback_frontend.config import FrontendConfig, load_config

LOCALHOST: Final = "localhost"
IPV4_LOOPBACK: Final = "127.0.0.1"
ACCOUNT_NAME_STATE: Final = "account-name"  # only for the greeting; never an authorization
# Set while the server refuses this browser's cookie (expired, revoked, account gone). It
# only withholds the cookie, so every page shows its guest version; it never grants anything.
SESSION_REFUSED_STATE: Final = "session-refused"


def session_token() -> str | None:
    value = st.context.cookies.get(config().session_cookie)
    return value if isinstance(value, str) and value else None


def server_transport(api_url: str) -> httpx.HTTPTransport | None:
    """An IPv4 loopback transport when the backend is addressed as ``localhost``.

    The local demo must use ``localhost`` (the browser follows the sign-in link there,
    and the cookie must reach Streamlit on the same host), but uvicorn listens on
    127.0.0.1 only. Where ``localhost`` resolves to ``::1`` first, every new connection
    tried IPv6 before IPv4: about 2.3 s per client on Windows (measured 2026-12-17),
    several times per page. Binding the client's side to 127.0.0.1 skips the IPv6
    attempt. Only Streamlit's own server-side calls use it; any other host (production
    is https and never loopback) keeps the default transport.
    """
    if urlsplit(api_url).hostname == LOCALHOST:
        return httpx.HTTPTransport(local_address=IPV4_LOOPBACK)
    return None


def _default_factory(config: FrontendConfig, token: str | None) -> FindBackApi:
    url = config.server_url
    return FindBackApi(url, token, transport=server_transport(url))


# Tests replace this to use a mocked transport; the app never does.
client_factory: Callable[[FrontendConfig, str | None], FindBackApi] = _default_factory


def config() -> FrontendConfig:
    return load_config()


def forget_refusal() -> None:
    """Try the browser's cookie again: the server decides anew on every page run."""
    st.session_state.pop(SESSION_REFUSED_STATE, None)


def session_refused() -> None:
    """The server refused the cookie: the rest of this page run is a guest's."""
    st.session_state[SESSION_REFUSED_STATE] = True
    st.session_state.pop(ACCOUNT_NAME_STATE, None)


def open_api() -> FindBackApi:
    refused = st.session_state.get(SESSION_REFUSED_STATE) is True
    return client_factory(config(), None if refused else session_token())
