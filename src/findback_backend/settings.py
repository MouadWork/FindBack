"""Backend settings: environment profiles and startup safety checks.

Implements docs/architecture.md section 4 (emulators and real projects kept strictly
apart) and section 8.1 (the Ollama loopback rule). A configuration that mixes profiles,
for example emulator variables in production or a real project in development,
fails validation, so the backend refuses to start.
"""

import os
import re
import secrets
from enum import StrEnum
from pathlib import Path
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

from findback_backend.security.ollama_url import is_loopback_host, ollama_url_problem
from findback_contracts.auth import PROD_SESSION_COOKIE, SESSION_COOKIE
from findback_contracts.limits import DETECTIONS_MAX


class Environment(StrEnum):
    DEV = "dev"
    TEST = "test"
    PREVIEW = "preview"  # a real Firebase project, with the site on this computer only
    PROD = "prod"


EMULATOR_PROFILES = frozenset({Environment.DEV, Environment.TEST})
DEMO_PROJECT_PREFIX = "demo-"
TEST_PROJECT_ID = "demo-findback-test"
DEFAULT_DEV_FRONTEND_ORIGIN = "http://localhost:8501"
DEFAULT_DEV_BACKEND_URL = "http://localhost:8000"
# The Auth emulator accepts any API key; dev/test never hold a real one (P6-6).
DEV_FIREBASE_WEB_API_KEY = "demo-api-key"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
GEMINI_DAILY_CAP_DEFAULT = 200
# The original's model (section 8.1); to be confirmed against Google's model list before use.
GEMINI_MODEL_DEFAULT = "gemini-3.5-flash-lite"
# A plain Gemini model name such as gemini-2.5-flash-lite: no path, query or spaces.
GEMINI_MODEL_PATTERN = r"[a-z0-9][a-z0-9.\-]{0,63}"
# Local object detection (architecture section 8.6, amendment Y1).
# Measured on labelled photos, see docs/detector_evaluation.md.
DETECTOR_MIN_CONFIDENCE_DEFAULT = 0.30
# The square size the model was exported for: 416 for YOLOX-Tiny, 640 for YOLOX-S.
DETECTOR_INPUT_SIZE_DEFAULT = 416
DETECTOR_INPUT_SIZE_MIN = 320
DETECTOR_INPUT_SIZE_MAX = 1280
# 1: the whole photo only. 2: also four overlapping quarters, which finds small objects but
# takes five network passes instead of one.
DETECTOR_TILES_DEFAULT = 2
DETECTOR_TILES_MAX = 3
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# P6-4 / D7-1: the HMAC master key for signed tokens (OAuth state, logout tickets).
TOKEN_SIGNING_KEY_MIN_BYTES = 32  # counted as UTF-8 bytes

SESSION_TTL_MIN_SECONDS = 5 * 60  # Firebase session cookie minimum
SESSION_TTL_MAX_SECONDS = 14 * 24 * 3600  # Firebase session cookie maximum
SESSION_TTL_DEFAULT_SECONDS = 5 * 24 * 3600

FIRESTORE_EMULATOR_VAR = "FIRESTORE_EMULATOR_HOST"
AUTH_EMULATOR_VAR = "FIREBASE_AUTH_EMULATOR_HOST"
# Every emulator variable the Firebase SDKs honour. None may exist with a real project.
ALL_EMULATOR_VARS = (
    FIRESTORE_EMULATOR_VAR,
    AUTH_EMULATOR_VAR,
    "FIREBASE_STORAGE_EMULATOR_HOST",
    "FIREBASE_DATABASE_EMULATOR_HOST",
    "FIREBASE_EMULATOR_HUB",
)

PROJECT_ID_MIN_LENGTH = 6
PROJECT_ID_MAX_LENGTH = 30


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
        # A refusal is printed at startup: name the problems, never the values (secrets).
        hide_input_in_errors=True,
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
    # and the Firebase Web API key used for signInWithIdp. Both required in prod; preview
    # needs the key only.
    backend_public_url: str | None = None
    firebase_web_api_key: SecretStr | None = None
    session_ttl_seconds: int = Field(
        default=SESSION_TTL_DEFAULT_SECONDS,
        ge=SESSION_TTL_MIN_SECONDS,
        le=SESSION_TTL_MAX_SECONDS,
    )
    # P6-4: required in prod; the others use a random key per process when unset.
    token_signing_key: SecretStr | None = None
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    # Gemini calls per UTC day for all users together; 0 allows none. Counted in memory.
    gemini_daily_cap: int = Field(default=GEMINI_DAILY_CAP_DEFAULT, ge=0)
    gemini_model: str = Field(default=GEMINI_MODEL_DEFAULT, pattern=f"^{GEMINI_MODEL_PATTERN}$")
    ai_providers_enabled: bool | None = None
    ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL
    ollama_allow_private_network: bool = False
    # Which local models to use; none is chosen yet (that needs its own approval).
    ollama_text_model: str | None = None
    ollama_vision_model: str | None = None
    # Local object detection (section 8.6). Off by default. The model is a local file whose
    # SHA-256 must be pinned here; the app never downloads it (scripts/fetch_detector_model.py
    # is a separate, manual setup step).
    detector_enabled: bool = False
    detector_model_path: Path | None = None
    detector_model_sha256: str | None = None
    detector_min_confidence: float = Field(
        default=DETECTOR_MIN_CONFIDENCE_DEFAULT, gt=0.0, le=1.0, allow_inf_nan=False
    )
    detector_max_detections: int = Field(default=DETECTIONS_MAX, ge=1, le=DETECTIONS_MAX)
    detector_input_size: int = Field(
        default=DETECTOR_INPUT_SIZE_DEFAULT,
        ge=DETECTOR_INPUT_SIZE_MIN,
        le=DETECTOR_INPUT_SIZE_MAX,
        multiple_of=32,
    )
    detector_tiles: int = Field(default=DETECTOR_TILES_DEFAULT, ge=1, le=DETECTOR_TILES_MAX)
    # Outside prod, when no key is configured: lives as long as this Settings object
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

    @field_validator("detector_model_path", "detector_model_sha256", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        # An empty line in .env (as in .env.example) means "not set", not the current folder.
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("detector_model_sha256")
    @classmethod
    def _check_sha256(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if _SHA256_HEX.fullmatch(value) is None:
            raise ValueError("detector model SHA-256 must be 64 hexadecimal digits")
        return value

    @model_validator(mode="after")
    def _check_profile_consistency(self) -> Self:
        problems: list[str] = []
        if self.env in EMULATOR_PROFILES:
            problems += self._emulator_profile_problems()
        else:
            problems += self._real_project_problems()
        if self.env is Environment.TEST:
            problems += self._test_profile_problems()
        problems += self._ollama_problems()
        problems += self._signing_key_problems()
        problems += self._detector_problems()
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
            if not is_loopback_host(host):
                problems.append(f"{var} must point to a loopback address, got {value!r}")
            # The Firebase Admin SDK reads these from the process environment, not from
            # these settings, so a value supplied only through a .env file would be ignored
            # by the SDK. Require the real environment variable to match.
            if os.environ.get(var) != value:
                problems.append(f"{var} must be set in the process environment to {value!r}")
        if self.google_oauth_client_id is not None or self.google_oauth_client_secret is not None:
            problems.append(f"{self.env} must not contain Google OAuth client credentials")
        return problems

    def _real_project_problems(self) -> list[str]:
        """``prod`` and ``preview``: a real project, and never an emulator."""
        problems: list[str] = []
        if self.firebase_project_id.startswith(DEMO_PROJECT_PREFIX):
            problems.append(f"{self.env} must not use a 'demo-*' project ID")
        present = [var for var in ALL_EMULATOR_VARS if os.environ.get(var)]
        if self.firestore_emulator_host is not None or self.firebase_auth_emulator_host is not None:
            present.append("emulator host settings")
        if present:
            problems.append(
                f"{self.env} must not have emulator configuration: " + ", ".join(present)
            )
        for label, variable, value in (
            ("frontend origin", "FINDBACK_FRONTEND_ORIGIN", self.frontend_origin),
            ("backend public URL", "FINDBACK_BACKEND_PUBLIC_URL", self.backend_public_url),
        ):
            problems += self._real_project_origin_problems(label, variable, value)
        # Google sign-in is optional (email accounts always work), but never half set up.
        if bool(self.google_oauth_client_id) is not bool(
            self.google_oauth_client_secret and self.google_oauth_client_secret.get_secret_value()
        ):
            problems.append(
                f"{self.env} requires both the Google OAuth client ID and secret, or neither"
            )
        if self.firebase_web_api_key is None or not self.firebase_web_api_key.get_secret_value():
            problems.append(f"{self.env} requires FINDBACK_FIREBASE_WEB_API_KEY")
        return problems

    def _real_project_origin_problems(
        self, label: str, variable: str, value: str | None
    ) -> list[str]:
        """``prod`` is public and https; ``preview`` never leaves this computer."""
        if value is None:
            # preview falls back to http://localhost, like dev.
            return [f"prod requires {variable}"] if self.env is Environment.PROD else []
        origin = urlsplit(value)
        loopback = origin.hostname is not None and is_loopback_host(origin.hostname)
        if self.env is Environment.PREVIEW:
            # Its session cookie is not Secure, so it must never travel over a network.
            return [] if loopback else [f"preview {label} must be a loopback address"]
        problems: list[str] = []
        if origin.scheme != "https":
            problems.append(f"prod {label} must use https")
        if loopback:
            problems.append(f"prod {label} must not be a loopback address")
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

    def _detector_problems(self) -> list[str]:
        if self.detector_enabled and (
            self.detector_model_path is None or self.detector_model_sha256 is None
        ):
            return [
                "FINDBACK_DETECTOR_ENABLED requires FINDBACK_DETECTOR_MODEL_PATH and "
                "FINDBACK_DETECTOR_MODEL_SHA256 (a model is never used unverified)"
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
        problem = ollama_url_problem(
            self.ollama_base_url, allow_private_network=self.ollama_allow_private_network
        )
        return [problem] if problem is not None else []

    # Derived, read-only profile properties ------------------------------------------

    @property
    def uses_emulators(self) -> bool:
        return self.env in EMULATOR_PROFILES

    @property
    def cookie_secure(self) -> bool:
        return self.env is Environment.PROD

    @property
    def session_cookie_name(self) -> str:
        return PROD_SESSION_COOKIE if self.env is Environment.PROD else SESSION_COOKIE

    @property
    def dev_routes_enabled(self) -> bool:
        return self.env in EMULATOR_PROFILES

    @property
    def diagnostics_enabled(self) -> bool:
        return self.env in EMULATOR_PROFILES

    @property
    def api_docs_enabled(self) -> bool:
        return self.env in EMULATOR_PROFILES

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
        return DEV_FIREBASE_WEB_API_KEY  # emulator profiles only: a real project needs its key

    @property
    def effective_token_signing_key(self) -> bytes:
        if self.token_signing_key is not None:
            return self.token_signing_key.get_secret_value().encode("utf-8")
        return self._process_signing_key  # never in prod, which requires the key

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
