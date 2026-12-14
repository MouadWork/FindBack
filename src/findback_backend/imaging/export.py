"""Export the reviewed image as a JPEG small enough to live inside an item."""

import io
from typing import Final

from PIL import Image

MAX_THUMBNAIL_BYTES: Final = 220_000  # as in the original
# 0.78 in steps of 0.1 as in the original, ending exactly at the 0.35 floor.
QUALITIES: Final = (78, 68, 58, 48, 38, 35)


class ThumbnailTooLargeError(Exception):
    """Even the lowest quality does not fit."""


def export_jpeg(image: Image.Image, max_bytes: int = MAX_THUMBNAIL_BYTES) -> bytes:
    """The best quality that fits. Only pixels are written: no EXIF, comment or profile."""
    clean = Image.frombytes("RGB", image.size, image.convert("RGB").tobytes())
    for quality in QUALITIES:
        buffer = io.BytesIO()
        clean.save(buffer, format="JPEG", quality=quality)
        if buffer.tell() <= max_bytes:
            return buffer.getvalue()
    raise ThumbnailTooLargeError
