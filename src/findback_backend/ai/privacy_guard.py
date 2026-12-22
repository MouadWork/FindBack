"""The privacy guard: nothing ``PRIVATE`` ever reaches a cloud provider (section 8.2)."""

from collections.abc import Iterable

from findback_backend.ai.sensitivity import Part, Sensitivity


class PrivacyViolation(Exception):  # noqa: N818 (the name the architecture uses)
    """Private content was about to go to the cloud. A bug, never an outage.

    It is not an ``AIUnavailableError``, so no fallback can hide it. The message holds
    no content.
    """


def all_public(parts: Iterable[Part]) -> bool:
    return all(part.sensitivity is Sensitivity.PUBLIC for part in parts)


def require_public(parts: Iterable[Part]) -> None:
    if not all_public(parts):
        raise PrivacyViolation("private content must not reach a cloud provider")
