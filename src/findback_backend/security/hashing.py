"""Canonical JSON and SHA-256 (architecture section 7.4).

The canonical form has sorted keys, no extra whitespace and keeps non-ASCII text as
is, so the same data always gives the same hash.
"""

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
