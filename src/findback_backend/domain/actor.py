"""The authenticated caller (architecture section 5.2).

``sanitize_display_name`` is ported from the original ``sanitizeOwnerDisplayName``
(``src/lib/firestore.ts``): a display name never contains an email address.
"""

from dataclasses import dataclass
from typing import Final, Self

from findback_contracts.limits import OWNER_NAME_MAX

DEFAULT_DISPLAY_NAME: Final = "Campus Student"


def sanitize_display_name(display_name: str | None) -> str:
    """Trimmed name of at most 80 characters, with anything from the first ``@`` removed."""
    cleaned = (display_name or "").strip()
    if not cleaned:
        return DEFAULT_DISPLAY_NAME
    if "@" in cleaned:
        return cleaned.split("@")[0][:OWNER_NAME_MAX] or DEFAULT_DISPLAY_NAME
    return cleaned[:OWNER_NAME_MAX]


@dataclass(frozen=True)
class Actor:
    """A signed-in user. Build it with ``Actor.create`` so the name is always cleaned."""

    uid: str
    display_name: str

    def __post_init__(self) -> None:
        if not self.uid:
            raise ValueError("an actor needs a uid")
        if self.display_name != sanitize_display_name(self.display_name):
            raise ValueError("display name must be sanitized (use Actor.create)")

    @classmethod
    def create(cls, uid: str, display_name: str | None) -> Self:
        return cls(uid=uid, display_name=sanitize_display_name(display_name))
