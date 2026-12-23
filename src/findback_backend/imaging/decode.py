"""Decode an untrusted upload into a small, upright, metadata-free RGB image.

The format is taken from the content, never from the file name or declared type. The
size in the header is checked before any pixel is decoded. The result is rebuilt from
its pixels alone, so EXIF, GPS, comments and colour profiles cannot travel further.
"""

import io
from typing import Final

from PIL import Image

from findback_contracts.limits import PHOTO_MAX_PIXELS

ACCEPTED_FORMATS: Final = ("JPEG", "PNG", "WEBP")
MAX_DIMENSION: Final = 640  # as in the original
# Object detection only: a small object in a large photo is lost at 640 px. At this size a
# quarter of the photo (one detector tile) still fills the 640 px network input.
DETAIL_DIMENSION: Final = 1280
# Transparent areas become white; whatever colour hides beneath them is dropped.
BACKGROUND: Final = (255, 255, 255, 255)

_ORIENTATION_TAG: Final = 0x0112
_TRANSPOSE: Final = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


class InvalidImageError(Exception):
    """The upload is not a usable image. The message is a fixed label, safe to log."""


def fitted_size(width: int, height: int, limit: int = MAX_DIMENSION) -> tuple[int, int]:
    """The size that fits ``limit``, never larger than the photo itself."""
    scale = min(1.0, limit / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _to_8_bit(image: Image.Image) -> Image.Image:
    """RGB, or RGBA when any transparency exists."""
    if image.mode.startswith("I"):  # 16-bit greyscale PNG: scale down, do not clip
        return image.convert("I").point(lambda value: value * (1 / 256)).convert("RGB")
    return image.convert("RGBA" if image.has_transparency_data else "RGB")


def _decode(data: bytes, limit: int) -> Image.Image:
    with Image.open(io.BytesIO(data), formats=ACCEPTED_FORMATS) as image:
        if image.width * image.height > PHOTO_MAX_PIXELS:
            raise InvalidImageError("too many pixels")
        # JPEG only: decode at a reduced scale that is still larger than the target.
        if limit == MAX_DIMENSION:
            image.draft("RGB", (2 * limit, 2 * limit))
        else:
            image.draft("RGB", fitted_size(*image.size, limit))
        image.load()
        orientation = image.getexif().get(_ORIENTATION_TAG)
        small = _to_8_bit(image)
    small = small.resize(fitted_size(*small.size, limit), Image.Resampling.LANCZOS)
    if small.mode == "RGBA":
        small = Image.alpha_composite(Image.new("RGBA", small.size, BACKGROUND), small)
        small = small.convert("RGB")
    if orientation in _TRANSPOSE:
        small = small.transpose(_TRANSPOSE[orientation])
    return Image.frombytes("RGB", small.size, small.tobytes())


def decode_photo(data: bytes, limit: int = MAX_DIMENSION) -> Image.Image:
    """The resized photo, or ``InvalidImageError`` for anything that cannot be used.

    ``limit`` is ``DETAIL_DIMENSION`` for the detector's own copy; everything a user sees,
    reviews or publishes uses the default.
    """
    try:
        return _decode(data, limit)
    except (InvalidImageError, MemoryError):
        raise
    except Exception as exc:
        # Decoders raise many error types on damaged or hostile files (OSError,
        # SyntaxError, struct.error, DecompressionBombError, ...): all mean the same here.
        raise InvalidImageError(f"decode failed: {type(exc).__name__}") from None
