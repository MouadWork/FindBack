"""Backend settings: environment profiles and startup safety checks.

Implements docs/architecture.md section 4 (dev/test/prod kept strictly apart)
and section 8.1 (the Ollama loopback rule). A configuration that mixes profiles,
for example emulator variables in production or a real project in development,
fails validation, so the backend refuses to start.
"""

import ipaddress
import os
import secrets
from enum import StrEnum
from typing import Self
from urllib.parse import urlsplit

from pydantic import (
    AliasChoices,
    Field,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    DEV = "dev"
    TEST = "test"
    PROD = "prod"


EMULATOR_PROFILES = frozenset({Environment.DEV, Environment.TEST})
DEMO_PROJECT_PREFIX = "demo-"
TEST_PROJECT_ID = "demo-findback-test"
DEFAULT_DEV_FRONTEND_ORIGIN = "http://localhost:8501"
DEFAULT_DEV_BACKEND_URL = "http://localhost:8000"
# The Auth emulator accepts any API key; dev/test never hold a real one (P6-6).
DEV_FIREBASE_WEB_API_KEY = "demo-api-key"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
# P6-4 / D7-1: the HMAC master key for signed tokens (OAuth state, logout tickets).
TOKEN_SIGNING_KEY_MIN_BYTES = 32  # counted as UTF-8 bytes

SESSION_TTL_MIN_SECONDS = 5 * 60  # Firebase session cookie minimum
SESSION_TTL_MAX_SECONDS = 14 * 24 * 3600  # Firebase session cookie maximum
SESSION_TTL_DEFAULT_SECONDS = 5 * 24 * 3600

FIRESTORE_EMULATOR_VAR = "FIRESTORE_EMULATOR_HOST"
AUTH_EMULATOR_VAR = "FIREBASE_AUTH_EMULATOR_HOST"
# Every emulator variable the Firebase SDKs honour. None may exist in production.
ALL_EMULATOR_VARS = (
    FIRESTORE_EMULATOR_VAR,
    AUTH_EMULATOR_VAR,
    "FIREBASE_STORAGE_EMULATOR_HOST",
    "FIREBASE_DATABASE_EMULATOR_HOST",
    "FIREBASE_EMULATOR_HUB",
)

LOOPBACK_HOST_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
PROJECT_ID_MIN_LENGTH = 6
PROJECT_ID_MAX_LENGTH = 30


def _is_loopback_host(host: str) -> bool:
    if host.lower() in LOOPBACK_HOST_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _split_host_port(value: str) -> tuple[str, int]:
    """Split an emulator ``host:port`` value (IPv6 hosts in brackets)."""
    parsed = urlsplit(f"//{value}")
    if parsed.hostname is None or parsed.port is None or parsed.path or parsed.query:
        raise ValueError(f"expected host:port, got {value!r}")
    return parsed.hostname, parsed.port


def _validate_origin(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"origin must be an absolute http(s) URL, got {value!r}")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment or parsed.username:
        raise ValueError(f"origin must be scheme://host[:port] only, got {value!r}")
    return value.rstrip("/")


class Settings(BaseSettings):
    """Validated backend configuration. Construct once at startup."""

    model_config = SettingsConfigDict(
        env_prefix="FINDBACK_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
    )

    env: Environment
    firebase_project_id: str
    # The pydantic mypy plugin reports every AliasChoices alias when validate_by_name is off,
    # even on optional fields. Both fields default to None and accept their own field name as
    # an alias, so construction by field name is unaffected (validate_by_name stays off).
    firestore_emulator_host: str | None = Field(  # type: ignore[pydantic-alias]
        default=None,
        validation_alias=AliasChoices("firestore_emulator_host", FIRESTORE_EMULATOR_VAR),
    )
    firebase_auth_emulator_host: str | None = Field(  # type: ignore[pydantic-alias]
        default=None,
        validation_alias=AliasChoices("firebase_auth_emulator_host", AUTH_EMULATOR_VAR),
    )
    frontend_origin: str | None = None
    # P6-6: the backend's own public origin (OAuth redirect URI, dev login form origin)
    # and the Firebase Web API key used for signInWithIdp. Both required in prod.
    backend_public_url: str | None = None
    firebase_web_api_key: SecretStr | None = None
    session_ttl_seconds: int = Field(
        default=SESSION_TTL_DEFAULT_SECONDS,
        ge=SESSION_TTL_MIN_SECONDS,
        le=SESSION_TTL_MAX_SECONDS,
    )
    # P6-4: required in prod; dev/test use a random key per process when unset.
    token_signing_key: SecretStr | None = None
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    ai_providers_enabled: bool | None = None
    ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL
    ollama_allow_private_network: bool = False
    # Dev/test only, when no key is configured: lives as long as this Settings object
    # (one per process), so tokens signed before a restart are refused afterwards.
    _process_signing_key: bytes = PrivateAttr(
        default_factory=lambda: secrets.token_bytes(TOKEN_SIGNING_KEY_MIN_BYTES)
    )

    @field_validator("firebase_project_id")
    @classmethod
    def _check_project_id_format(cls, value: str) -> str:
        allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-")
        if not (PROJECT_ID_MIN_LENGTH <= len(value) <= PROJECT_ID_MAX_LENGTH):
            raise ValueError("Firebase project ID must be 6-30 characters")
        if not value[0].isalpha() or not set(value) <= allowed or value.endswith("-"):
            raise ValueError("Firebase project ID must be lowercase letters, digits and hyphens")
        return value

    @field_validator("frontend_origin", "backend_public_url")
    @classmethod
    def _check_origin(cls, value: str | None) -> str | None:
        return None if value is None else _validate_origin(value)

    @model_validator(mode="after")
    def _check_profile_consistency(self) -> Self:
        problems: list[str] = []
        if self.env in EMULATOR_PROFILES:
            problems += self._emulator_profile_problems()
        else:
            problems += self._production_problems()
        if self.env is Environment.TEST:
            problems += self._test_profile_problems()
        problems += self._ollama_problems()
        problems += self._signing_key_problems()
        if problems:
            raise ValueError("unsafe configuration refused: " + "; ".join(problems))
        return self

    def _emulator_profile_problems(self) -> list[str]:
        problems: list[str] = []
        if not self.firebase_project_id.startswith(DEMO_PROJECT_PREFIX):
            problems.append(
                f"{self.env} requires a '{DEMO_PROJECT_PREFIX}*' project ID (never a real project)"
            )
        for var, value in (
            (FIRESTORE_EMULATOR_VAR, self.firestore_emulator_host),
            (AUTH_EMULATOR_VAR, self.firebase_auth_emulator_host),
        ):
            if value is None:
                problems.append(f"{self.env} requires {var}")
                continue
            try:
                host, _port = _split_host_port(value)
            except ValueError as exc:
                problems.append(f"{var}: {exc}")
                continue
            if not _is_loopback_host(host):
                problems.append(f"{var} must point to a loopback address, got {value!r}")
            # The Firebase Admin SDK reads these from the process environment, not from
            # these settings, so a value supplied only through a .env file would be ignored
            # by the SDK. Require the real environment variable to match.
            if os.environ.get(var) != value:
                problems.append(f"{var} must be set in the process environment to {value!r}")
        if self.google_oauth_client_id is not None or self.google_oauth_client_secret is not None:
            problems.append(f"{self.env} must not contain Google OAuth client credentials")
        return problems

    def _production_problems(self) -> list[str]:
        problems: list[str] = []
        if self.firebase_project_id.startswith(DEMO_PROJECT_PREFIX):
            problems.append("prod must not use a 'demo-*' project ID")
        present = [var for var in ALL_EMULATOR_VARS if os.environ.get(var)]
        if self.firestore_emulator_host is not None or self.firebase_auth_emulator_host is not None:
            present.append("emulator host settings")
        if present:
            problems.append("prod must not have emulator configuration: " + ", ".join(present))
        for label, variable, value in (
            ("frontend origin", "FINDBACK_FRONTEND_ORIGIN", self.frontend_origin),
            ("backend public URL", "FINDBACK_BACKEND_PUBLIC_URL", self.backend_public_url),
        ):
            if value is None:
                problems.append(f"prod requires {variable}")
                continue
            origin = urlsplit(value)
            if origin.scheme != "https":
                problems.append(f"prod {label} must use https")
            if origin.hostname is not None and _is_loopback_host(origin.hostname):
                problems.append(f"prod {label} must not be a loopback address")
        if not self.google_oauth_client_id or self.google_oauth_client_secret is None:
            problems.append("prod requires Google OAuth client ID and secret")
        if self.firebase_web_api_key is None or not self.firebase_web_api_key.get_secret_value():
            problems.append("prod requires FINDBACK_FIREBASE_WEB_API_KEY")
        return problems

    def _signing_key_problems(self) -> list[str]:
        # Checked here rather than in a field validator so that the refusal can never
        # echo the key: only its length requirement is reported.
        if self.token_signing_key is None:
            if self.env is Environment.PROD:
                return ["prod requires FINDBACK_TOKEN_SIGNING_KEY"]
            return []
        size = len(self.token_signing_key.get_secret_value().encode("utf-8"))
        if size < TOKEN_SIGNING_KEY_MIN_BYTES:
            return [
                f"FINDBACK_TOKEN_SIGNING_KEY must be at least {TOKEN_SIGNING_KEY_MIN_BYTES} "
                "bytes (UTF-8)"
            ]
        return []

    def _test_profile_problems(self) -> list[str]:
        problems: list[str] = []
        if self.gemini_api_key is not None:
            problems.append("test must never hold a Gemini API key")
        if self.ai_providers_enabled:
            problems.append("test must not enable real AI providers (fakes only)")
        return problems

    def _ollama_problems(self) -> list[str]:
        parsed = urlsplit(self.ollama_base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return [f"Ollama URL must be an absolute http(s) URL, got {self.ollama_base_url!r}"]
        host = parsed.hostname
        if _is_loopback_host(host):
            return []
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return [
                "Ollama URL must be a loopback address, or a private IP address when "
                "FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK=true (host names are not accepted)"
            ]
        if address.is_private and self.ollama_allow_private_network:
            return []
        if address.is_private:
            return [
                "Ollama on a private network requires FINDBACK_OLLAMA_ALLOW_PRIVATE_NETWORK=true"
            ]
        return ["Ollama must never be reached over a public address"]

    # Derived, read-only profile properties ------------------------------------------

    @property
    def uses_emulators(self) -> bool:
        return self.env in EMULATOR_PROFILES

    @property
    def cookie_secure(self) -> bool:
        return self.env is Environment.PROD

    @property
    def session_cookie_name(self) -> str:
        return "__Host-findback_session" if self.env is Environment.PROD else "findback_session"

    @property
    def dev_routes_enabled(self) -> bool:
        return self.env in EMULATOR_PROFILES

    @property
    def diagnostics_enabled(self) -> bool:
        return self.env in EMULATOR_PROFILES

    @property
    def api_docs_enabled(self) -> bool:
        return self.env is not Environment.PROD

    @property
    def effective_frontend_origin(self) -> str:
        if self.frontend_origin is not None:
            return self.frontend_origin
        return DEFAULT_DEV_FRONTEND_ORIGIN

    @property
    def effective_backend_public_url(self) -> str:
        if self.backend_public_url is not None:
            return self.backend_public_url
        return DEFAULT_DEV_BACKEND_URL

    @property
    def effective_firebase_web_api_key(self) -> str:
        if self.firebase_web_api_key is not None:
            return self.firebase_web_api_key.get_secret_value()
        return DEV_FIREBASE_WEB_API_KEY  # emulator profiles only: prod requires the key

    @property
    def effective_token_signing_key(self) -> bytes:
        if self.token_signing_key is not None:
            return self.token_signing_key.get_secret_value().encode("utf-8")
        return self._process_signing_key  # emulator profiles only: prod requires the key

    @property
    def allowed_origins(self) -> tuple[str, ...]:
        return (self.effective_frontend_origin,)

    @property
    def ai_providers_active(self) -> bool:
        if self.env is Environment.TEST:
            return False
        return self.ai_providers_enabled is not False


def load_settings() -> Settings:
    """Read settings from the environment (and .env). Raises if the configuration is unsafe."""
    return Settings()
