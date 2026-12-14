"""Short-lived signed tokens (architecture sections 5.1, 5.4 and 8.4).

One HMAC-SHA256 signer serves every server-issued token: the OAuth state cookie and
logout tickets (Phase 6), and the photo check and approval tokens (Phase 7).

Token format, four dot-separated ASCII parts::

    v1.<key id>.<body>.<signature>

* ``body`` is the canonical JSON payload, base64url without padding:
  ``{"v": 1, "pur": <purpose>, "iat": <s>, "exp": <s>, "jti": <random>, "dat": {...}}``.
* ``signature`` is HMAC-SHA256 over ``v1.<key id>.<body>``, base64url without padding.
* Each purpose signs with its own key, derived from the master key for ``key id``
  (architecture 8.4: separate keys per token kind, each with a key ID for rotation).
  A token made for one purpose therefore never verifies for another.

Verification checks the signature (constant time) before reading the payload. Every
refusal raises ``InvalidTokenError`` with the fixed message "invalid token": nothing
from the token is echoed. ``reason`` is for logs and tests only, never for clients.
"""

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from findback_backend.domain.clock import Clock, SystemClock
from findback_backend.security.hashing import canonical_json

TOKEN_VERSION = 1
VERSION_PREFIX = f"v{TOKEN_VERSION}"
MIN_KEY_BYTES = 32  # decision P6-4
MAX_TTL_SECONDS = 24 * 3600
MAX_TOKEN_CHARS = 4096
SIGNATURE_BYTES = hashlib.sha256().digest_size
TOKEN_ID_BYTES = 16

_KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,16}")
_B64URL = re.compile(r"[A-Za-z0-9_-]+")
_PAYLOAD_KEYS = frozenset({"v", "pur", "iat", "exp", "jti", "dat"})
_KEY_DERIVATION_LABEL = b"findback-token-key|v1|"

Reason = Literal[
    "malformed", "unsupported_version", "unknown_key", "bad_signature", "wrong_purpose", "expired"
]


class TokenPurpose(StrEnum):
    OAUTH_STATE = "oauth_state"
    LOGOUT_TICKET = "logout_ticket"
    PHOTO_CHECK = "photo_check"
    PHOTO_APPROVAL = "photo_approval"


class InvalidTokenError(Exception):
    """A token was refused. The message never contains any part of the token."""

    def __init__(self, reason: Reason) -> None:
        super().__init__("invalid token")
        self.reason: Reason = reason


@dataclass(frozen=True)
class VerifiedToken:
    purpose: TokenPurpose
    issued_at: int  # seconds since the epoch
    expires_at: int  # seconds since the epoch
    token_id: str  # random, unique per token (single-use checks key on it)
    data: dict[str, Any]


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    """Strict base64url: alphabet only, and the canonical encoding of its bytes.

    Re-encoding must give back the same text. Otherwise two different strings could
    carry the same signature, and a single-use check on the token text would miss it.
    """
    if not _B64URL.fullmatch(text):
        raise InvalidTokenError("malformed")
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise InvalidTokenError("malformed") from None
    if _b64encode(raw) != text:
        raise InvalidTokenError("malformed")
    return raw


def _purpose_key(master: bytes, purpose: TokenPurpose) -> bytes:
    label = _KEY_DERIVATION_LABEL + purpose.value.encode("ascii")
    return hmac.new(master, label, "sha256").digest()


def _reject_constant(_: str) -> Any:
    raise ValueError("NaN and Infinity are not allowed")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class TokenSigner:
    """Signs and verifies purpose-bound, expiring tokens.

    ``keys`` maps key IDs to master keys of at least 32 bytes. New tokens use
    ``active_key_id``; tokens signed with any listed key still verify, so a key can be
    rotated by adding the new one, switching ``active_key_id``, and removing the old
    one once its tokens have expired.
    """

    def __init__(
        self, keys: Mapping[str, bytes], active_key_id: str, *, clock: Clock | None = None
    ) -> None:
        if not keys:
            raise ValueError("at least one signing key is required")
        for key_id, key in keys.items():
            if not _KEY_ID.fullmatch(key_id):
                raise ValueError("key IDs must be 1-16 characters of [A-Za-z0-9_-]")
            if len(key) < MIN_KEY_BYTES:
                raise ValueError(f"signing keys must be at least {MIN_KEY_BYTES} bytes")
        if active_key_id not in keys:
            raise ValueError("the active key ID must be one of the keys")
        self._keys = dict(keys)
        self._active_key_id = active_key_id
        self._clock: Clock = clock if clock is not None else SystemClock()

    def sign(
        self,
        purpose: TokenPurpose,
        ttl_seconds: int,
        data: Mapping[str, Any] | None = None,
    ) -> str:
        if not _is_int(ttl_seconds) or not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
            raise ValueError(f"ttl_seconds must be an integer from 1 to {MAX_TTL_SECONDS}")
        issued_at = self._clock.now_ms() // 1000
        payload = {
            "v": TOKEN_VERSION,
            "pur": purpose.value,
            "iat": issued_at,
            "exp": issued_at + ttl_seconds,
            "jti": _b64encode(secrets.token_bytes(TOKEN_ID_BYTES)),
            "dat": dict(data or {}),
        }
        body = _b64encode(canonical_json(payload).encode("utf-8"))
        signed = f"{VERSION_PREFIX}.{self._active_key_id}.{body}"
        key = _purpose_key(self._keys[self._active_key_id], purpose)
        token = f"{signed}.{_b64encode(hmac.new(key, signed.encode('ascii'), 'sha256').digest())}"
        if len(token) > MAX_TOKEN_CHARS:
            raise ValueError("token data is too large")
        return token

    def verify(self, token: object, purpose: TokenPurpose) -> VerifiedToken:
        if not isinstance(token, str) or not token.isascii() or len(token) > MAX_TOKEN_CHARS:
            raise InvalidTokenError("malformed")
        parts = token.split(".")
        if len(parts) != 4:
            raise InvalidTokenError("malformed")
        version, key_id, body, signature = parts
        if version != VERSION_PREFIX:
            raise InvalidTokenError("unsupported_version")
        master = self._keys.get(key_id)
        if master is None:
            raise InvalidTokenError("unknown_key")
        raw_body = _b64decode(body)
        raw_signature = _b64decode(signature)
        if len(raw_signature) != SIGNATURE_BYTES:
            raise InvalidTokenError("malformed")
        signed = f"{version}.{key_id}.{body}".encode("ascii")
        expected = hmac.new(_purpose_key(master, purpose), signed, "sha256").digest()
        if not hmac.compare_digest(expected, raw_signature):
            raise InvalidTokenError("bad_signature")
        return self._check_payload(raw_body, purpose)

    def _check_payload(self, raw_body: bytes, purpose: TokenPurpose) -> VerifiedToken:
        try:
            payload = json.loads(raw_body.decode("utf-8"), parse_constant=_reject_constant)
        except (UnicodeDecodeError, ValueError):
            raise InvalidTokenError("malformed") from None
        if not isinstance(payload, dict) or set(payload) != _PAYLOAD_KEYS:
            raise InvalidTokenError("malformed")
        if not _is_int(payload["v"]) or payload["v"] != TOKEN_VERSION:
            raise InvalidTokenError("unsupported_version")
        if payload["pur"] != purpose.value:
            raise InvalidTokenError("wrong_purpose")
        issued_at, expires_at = payload["iat"], payload["exp"]
        token_id, data = payload["jti"], payload["dat"]
        if not (_is_int(issued_at) and _is_int(expires_at)) or not (
            0 < expires_at - issued_at <= MAX_TTL_SECONDS
        ):
            raise InvalidTokenError("malformed")
        if not isinstance(token_id, str) or not token_id or not isinstance(data, dict):
            raise InvalidTokenError("malformed")
        if self._clock.now_ms() >= expires_at * 1000:
            raise InvalidTokenError("expired")
        return VerifiedToken(purpose, issued_at, expires_at, token_id, data)
