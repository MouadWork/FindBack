"""What a task sends to a provider, with the sensitivity of every part.

Sensitivity has no default: each task must state it. The contents of a part never
appear in a ``repr``, so they cannot reach a log or a traceback by accident.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Sensitivity(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"


@dataclass(frozen=True)
class TextPart:
    text: str = field(repr=False)
    sensitivity: Sensitivity


@dataclass(frozen=True)
class ImagePart:
    """A JPEG image."""

    jpeg: bytes = field(repr=False)
    sensitivity: Sensitivity


type Part = TextPart | ImagePart


@dataclass(frozen=True)
class AIRequest:
    """One model call.

    ``instructions`` is fixed text written by us and goes into the system role. User
    data travels only in ``parts``, so it is never mixed with the instructions.
    ``schema`` is the JSON schema the reply must follow; replies are checked anyway.
    """

    task: str
    instructions: str = field(repr=False)
    parts: tuple[Part, ...]
    schema: Mapping[str, Any] = field(repr=False)
