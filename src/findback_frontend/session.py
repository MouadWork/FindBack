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

import streamlit as st

from findback_frontend.api_client import FindBackApi
from findback_frontend.config import FrontendConfig, load_config


def session_token() -> str | None:
    value = st.context.cookies.get(config().session_cookie)
    return value if isinstance(value, str) and value else None


def _default_factory(config: FrontendConfig, token: str | None) -> FindBackApi:
    return FindBackApi(config.api_url, token)


# Tests replace this to use a mocked transport; the app never does.
client_factory: Callable[[FrontendConfig, str | None], FindBackApi] = _default_factory


def config() -> FrontendConfig:
    return load_config()


def open_api() -> FindBackApi:
    return client_factory(config(), session_token())
