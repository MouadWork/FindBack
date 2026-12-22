"""Frontend configuration, read from the environment once per run.

The frontend knows only the backend's address and which environment it runs in. It
holds no Firebase setting, key or secret: everything goes through the FastAPI backend
(architecture section 1).

``FINDBACK_ENV`` is the backend's own variable (dev, test or prod; dev by default). It
selects the session cookie's name, exactly as the backend does: ``findback_session`` in
dev and test, ``__Host-findback_session`` in production. The frontend never accepts the
other name: a plain cookie in production could have been set by another host.
"""

import os
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlencode, urlsplit

from findback_contracts.auth import PROD_SESSION_COOKIE, SESSION_COOKIE

API_URL_VAR: Final = "FINDBACK_API_URL"
ENV_VAR: Final = "FINDBACK_ENV"
ENVIRONMENTS: Final = ("dev", "test", "prod")
PRODUCTION: Final = "prod"
DEFAULT_API_URL: Final = "http://localhost:8000"
API_PREFIX: Final = "/api/v1"
DEV_LOGIN_PATH: Final = "/auth/dev/login"
GOOGLE_START_PATH: Final = "/auth/google/start"
DEV_SIGN_IN_LABEL: Final = "Sign in (local demo)"
GOOGLE_SIGN_IN_LABEL: Final = "Sign in with Google"
LOGOUT_COMPLETE_PATH: Final = "/auth/logout/complete"


class ConfigError(ValueError):
    """The backend address or the environment name is not valid."""


@dataclass(frozen=True)
class FrontendConfig:
    api_url: str
    production: bool = False

    @property
    def session_cookie(self) -> str:
        """The one cookie name this environment's backend sets."""
        return PROD_SESSION_COOKIE if self.production else SESSION_COOKIE

    @property
    def dev_login_url(self) -> str:
        return f"{self.api_url}{API_PREFIX}{DEV_LOGIN_PATH}"

    @property
    def dev_tools(self) -> bool:
        """Development-only links (local sign-in, Diagnostics) are shown outside production.

        A production backend has neither route; hiding the links only tidies the
        interface; the backend still refuses them on its own.
        """
        return not self.production

    @property
    def sign_in_url(self) -> str:
        """Google sign-in in production (section 5.1); the emulator's dev login otherwise."""
        path = DEV_LOGIN_PATH if self.dev_tools else GOOGLE_START_PATH
        return f"{self.api_url}{API_PREFIX}{path}"

    @property
    def sign_in_label(self) -> str:
        return DEV_SIGN_IN_LABEL if self.dev_tools else GOOGLE_SIGN_IN_LABEL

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


def load_config() -> FrontendConfig:
    api_url = parse_api_url(os.environ.get(API_URL_VAR, DEFAULT_API_URL))
    production = parse_env(os.environ.get(ENV_VAR, "dev")) == PRODUCTION
    if production and urlsplit(api_url).scheme != "https":
        # The production cookie is Secure: over http the browser would never send it.
        raise ConfigError(f"{API_URL_VAR} must use https in production")
    return FrontendConfig(api_url=api_url, production=production)
