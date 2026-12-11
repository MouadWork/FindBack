"""Base models shared by every contract.

Two kinds of model, following architecture section 7.2 and decision C10:

* ``WriteModel``: data a client sends. Strict: unknown fields are rejected, strings
  are trimmed before their limits are checked, and every limit is enforced.
* ``ReadModel``: data the backend returns or reads back from storage. Lenient:
  unknown fields are ignored and optional values have defaults, so older stored
  documents can still be read.

JSON field names are camelCase on the wire (decision P2-1), as in the original
FindBack and in Firestore. Python code uses the snake_case field names.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class WriteModel(BaseModel):
    """Strict input model: unknown fields forbidden, strings trimmed, limits enforced."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class ReadModel(BaseModel):
    """Lenient output model: unknown fields ignored, documented defaults for optional data."""

    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class CreatedResponse(ReadModel):
    """Identifier of a newly created resource."""

    id: str
