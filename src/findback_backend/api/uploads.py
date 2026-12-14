"""Read a photo upload without it ever touching the disk.

Starlette's form parser moves files over 1 MB to a temporary file. The privacy promise
of section 8.4 is "held in memory only", so photo routes read the body here instead of
declaring form parameters. ``BodyLimitMiddleware`` bounds the whole body while it is read.
"""

from dataclasses import dataclass
from typing import Any, Final

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from findback_backend.api.errors import PAYLOAD_TOO_LARGE, ApiError
from findback_contracts.common import WriteModel
from findback_contracts.limits import PHOTO_MAX_BYTES

PHOTO_FIELD: Final = "photo"
FIELD_MAX_BYTES: Final = 32 * 1024  # the regions are the longest text field


class _InMemoryParser(MultiPartParser):
    spool_max_size = 0  # for a spooled file, 0 means: never move it to disk


@dataclass(frozen=True)
class PhotoUpload:
    photo: bytes
    fields: dict[str, str]


def _invalid(kind: str) -> RequestValidationError:
    return RequestValidationError([{"type": kind}])  # only the kind is ever logged


async def read_photo_upload(request: Request, max_fields: int = 0) -> PhotoUpload:
    """The one file ``photo`` and at most ``max_fields`` text fields, each sent once."""
    content_type = request.headers.get("content-type", "")
    if content_type.partition(";")[0].strip().lower() != "multipart/form-data":
        raise _invalid("multipart_required")
    parser = _InMemoryParser(
        request.headers,
        request.stream(),
        max_files=1,
        max_fields=max_fields,
        max_part_size=FIELD_MAX_BYTES,
    )
    try:
        form = await parser.parse()
    except MultiPartException:
        raise _invalid("multipart_invalid") from None
    try:
        photo: bytes | None = None
        fields: dict[str, str] = {}
        for name, value in form.multi_items():
            if isinstance(value, UploadFile):
                if name != PHOTO_FIELD:
                    raise _invalid("unexpected_file")
                if value.size is not None and value.size > PHOTO_MAX_BYTES:
                    raise ApiError(PAYLOAD_TOO_LARGE)
                photo = await value.read()
            elif name in fields:
                raise _invalid("duplicate_field")
            else:
                fields[name] = value
    finally:
        await form.close()
    if photo is None:
        raise _invalid("photo_missing")
    return PhotoUpload(photo, fields)


def parse_fields[M: WriteModel](model: type[M], fields: dict[str, Any]) -> M:
    """Validate text fields like a JSON body: any problem is ``422 validation_failed``."""
    try:
        return model.model_validate(fields)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_input=False)) from None
