"""Frontend configuration, read from the environment once per run.

The frontend knows only the backend's address and which environment it runs in. It
holds no Firebase setting, key or secret: everything goes through the FastAPI backend
(architecture section 1).

``FINDBACK_ENV`` is the backend's own variable (dev, test, preview or prod; dev by
default). It selects the session cookie's name, exactly as the backend does:
``__Host-findback_session`` in production, ``findback_session`` in the others, which stay on
this computer. The frontend never accepts the other name: a plain cookie in production could
have been set by another host.

``FINDBACK_API_INTERNAL_URL`` (optional) is where this server itself calls the API when both
run on one machine, for example ``http://127.0.0.1:8000`` behind one reverse proxy. It must be
a loopback address. The browser never sees it.
"""

import os
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlencode, urlsplit

from findback_contracts.auth import PROD_SESSION_COOKIE, SESSION_COOKIE

API_URL_VAR: Final = "FINDBACK_API_URL"
INTERNAL_URL_VAR: Final = "FINDBACK_API_INTERNAL_URL"
LOOPBACK: Final = frozenset({"localhost", "127.0.0.1", "::1"})
ENV_VAR: Final = "FINDBACK_ENV"
ENVIRONMENTS: Final = ("dev", "test", "preview", "prod")
PREVIEW: Final = "preview"
PRODUCTION: Final = "prod"
DEFAULT_API_URL: Final = "http://localhost:8000"
API_PREFIX: Final = "/api/v1"
LOGIN_PATH: Final = "/auth/login"
REGISTER_PATH: Final = "/auth/register"
SIGN_IN_LABEL: Final = "Sign in"
REGISTER_LABEL: Final = "Create an account"
LOGOUT_COMPLETE_PATH: Final = "/auth/logout/complete"


class ConfigError(ValueError):
    """The backend address or the environment name is not valid."""


@dataclass(frozen=True)
class FrontendConfig:
    api_url: str
    production: bool = False
    internal_url: str | None = None
    preview: bool = False

    @property
    def session_cookie(self) -> str:
        """The one cookie name this environment's backend sets."""
        return PROD_SESSION_COOKIE if self.production else SESSION_COOKIE

    @property
    def server_url(self) -> str:
        """Where this server itself calls the API; the browser always uses ``api_url``."""
        return self.internal_url or self.api_url

    @property
    def dev_tools(self) -> bool:
        """Development-only links (local sign-in, Diagnostics) go with the emulators.

        A backend with a real Firebase project has neither route; hiding the links only
        tidies the interface; the backend still refuses them on its own.
        """
        return not (self.production or self.preview)

    @property
    def sign_in_url(self) -> str:
        """The backend's sign-in page: email and password, and Google where it is set up.

        On a development backend that page also links to the quick demo sign-in.
        """
        return f"{self.api_url}{API_PREFIX}{LOGIN_PATH}"

    @property
    def register_url(self) -> str:
        return f"{self.api_url}{API_PREFIX}{REGISTER_PATH}"

    def logout_complete_url(self, ticket: str) -> str:
        query = urlencode({"ticket": ticket})
        return f"{self.api_url}{API_PREFIX}{LOGOUT_COMPLETE_PATH}?{query}"


def parse_api_url(value: str) -> str:
    """``scheme://host[:port]`` only: no path, query, fragment or credentials."""
    url = value.strip().rstrip("/")
    parts = urlsplit(url)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise ConfigError(f"{API_URL_VAR} must look like http://localhost:8000")
    return url


def parse_env(value: str) -> str:
    env = value.strip().lower()
    if env not in ENVIRONMENTS:
        raise ConfigError(f"{ENV_VAR} must be one of {', '.join(ENVIRONMENTS)}")
    return env


def parse_internal_url(value: str) -> str | None:
    """An address on this same machine, or None. Session cookies go there unencrypted."""
    if not value.strip():
        return None
    url = parse_api_url(value)
    if urlsplit(url).hostname not in LOOPBACK:
        raise ConfigError(f"{INTERNAL_URL_VAR} must be a loopback address")
    return url


def load_config() -> FrontendConfig:
    api_url = parse_api_url(os.environ.get(API_URL_VAR, DEFAULT_API_URL))
    env = parse_env(os.environ.get(ENV_VAR, "dev"))
    if env == PRODUCTION and urlsplit(api_url).scheme != "https":
        # The production cookie is Secure: over http the browser would never send it.
        raise ConfigError(f"{API_URL_VAR} must use https in production")
    if env == PREVIEW and urlsplit(api_url).hostname not in LOOPBACK:
        # Real sessions in a cookie that is not Secure: they must stay on this computer.
        raise ConfigError(f"{API_URL_VAR} must be a loopback address in preview")
    return FrontendConfig(
        api_url=api_url,
        production=env == PRODUCTION,
        internal_url=parse_internal_url(os.environ.get(INTERNAL_URL_VAR, "")),
        preview=env == PREVIEW,
    )
