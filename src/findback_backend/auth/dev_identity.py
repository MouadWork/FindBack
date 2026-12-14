"""Fake Google identities for the dev login (architecture section 5.5). Emulator only.

``fake_google_id_token`` builds an **unsigned** Google-style ID token. Only the Auth
emulator accepts such a token; real Firebase refuses it. It then goes through the same
production steps 4 to 8 (``SessionIssuer``). As a second line of defence behind the
router not being mounted in prod, the token is refused unless every one of these holds:

* the profile is ``dev`` or ``test`` and uses the emulators;
* the Firebase project ID starts with ``demo-``;
* the Auth emulator host is a loopback address, and the process environment variable
  that firebase-admin reads has exactly that value.
"""

import base64
import hashlib
import ipaddress
import json
import os
import re
import unicodedata
from dataclasses import dataclass

from findback_backend.domain.clock import Clock
from findback_backend.settings import (
    AUTH_EMULATOR_VAR,
    DEMO_PROJECT_PREFIX,
    EMULATOR_PROFILES,
    Settings,
)

DEV_GOOGLE_CLIENT_ID = "findback-dev-client"  # a constant: dev/test hold no OAuth client
GOOGLE_ISSUER = "https://accounts.google.com"
FAKE_TOKEN_TTL_SECONDS = 5 * 60
MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 80
_EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")


class DevIdentityRefusedError(Exception):
    """The configuration does not allow fake identities. Never shown to the client."""


class InvalidDevIdentityError(ValueError):
    """The dev login form was filled in wrongly. ``str()`` is a fixed, safe message."""


@dataclass(frozen=True)
class DevIdentity:
    email: str
    display_name: str


def parse_dev_identity(email: str, display_name: str) -> DevIdentity:
    """Normalise and check the dev login form. Messages never echo the input."""
    cleaned_email = email.strip().lower()
    if len(cleaned_email) > MAX_EMAIL_LENGTH or not _EMAIL.fullmatch(cleaned_email):
        raise InvalidDevIdentityError("Enter an email address such as amine@example.edu.")
    cleaned_name = display_name.strip()
    if not 1 <= len(cleaned_name) <= MAX_DISPLAY_NAME_LENGTH or any(
        unicodedata.category(char) == "Cc" for char in cleaned_name
    ):
        raise InvalidDevIdentityError(
            f"Enter a display name of 1 to {MAX_DISPLAY_NAME_LENGTH} characters."
        )
    return DevIdentity(email=cleaned_email, display_name=cleaned_name)


def _is_loopback(host_port: str) -> bool:
    host = host_port.rsplit(":", 1)[0].strip("[]")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def ensure_dev_identity_allowed(settings: Settings) -> None:
    """Raise ``DevIdentityRefusedError`` unless fake identities are safe here."""
    host = settings.firebase_auth_emulator_host
    if (
        settings.env not in EMULATOR_PROFILES
        or not settings.uses_emulators
        or not settings.firebase_project_id.startswith(DEMO_PROJECT_PREFIX)
        or host is None
        or not _is_loopback(host)
        or os.environ.get(AUTH_EMULATOR_VAR) != host
    ):
        raise DevIdentityRefusedError("fake identities are allowed only against the emulator")


def _b64(data: dict[str, object]) -> str:
    raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def dev_subject(email: str) -> str:
    """A stable Google ``sub`` for an email, so the same email is the same Firebase user."""
    return "dev-" + hashlib.sha256(email.encode()).hexdigest()[:32]


def fake_google_id_token(settings: Settings, identity: DevIdentity, clock: Clock) -> str:
    """An unsigned Google ID token (``alg: none``) that only the Auth emulator accepts."""
    ensure_dev_identity_allowed(settings)
    now = clock.now_ms() // 1000
    claims: dict[str, object] = {
        "iss": GOOGLE_ISSUER,
        "aud": DEV_GOOGLE_CLIENT_ID,
        "sub": dev_subject(identity.email),
        "email": identity.email,
        "email_verified": True,
        "name": identity.display_name,
        "iat": now,
        "exp": now + FAKE_TOKEN_TTL_SECONDS,
    }
    return f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(claims)}."
