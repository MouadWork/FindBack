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


def fitted_size(width: int, height: int) -> tuple[int, int]:
    """The size that fits ``MAX_DIMENSION``, never larger than the photo itself."""
    scale = min(1.0, MAX_DIMENSION / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _to_8_bit(image: Image.Image) -> Image.Image:
    """RGB, or RGBA when any transparency exists."""
    if image.mode.startswith("I"):  # 16-bit greyscale PNG: scale down, do not clip
        return image.convert("I").point(lambda value: value * (1 / 256)).convert("RGB")
    return image.convert("RGBA" if image.has_transparency_data else "RGB")


def _decode(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data), formats=ACCEPTED_FORMATS) as image:
        if image.width * image.height > PHOTO_MAX_PIXELS:
            raise InvalidImageError("too many pixels")
        # JPEG only: decode at a reduced scale that is still at least twice the target.
        image.draft("RGB", (2 * MAX_DIMENSION, 2 * MAX_DIMENSION))
        image.load()
        orientation = image.getexif().get(_ORIENTATION_TAG)
        small = _to_8_bit(image)
    small = small.resize(fitted_size(*small.size), Image.Resampling.LANCZOS)
    if small.mode == "RGBA":
        small = Image.alpha_composite(Image.new("RGBA", small.size, BACKGROUND), small)
        small = small.convert("RGB")
    if orientation in _TRANSPOSE:
        small = small.transpose(_TRANSPOSE[orientation])
    return Image.frombytes("RGB", small.size, small.tobytes())


def decode_photo(data: bytes) -> Image.Image:
    """The resized photo, or ``InvalidImageError`` for anything that cannot be used."""
    try:
        return _decode(data)
    except (InvalidImageError, MemoryError):
        raise
    except Exception as exc:
        # Decoders raise many error types on damaged or hostile files (OSError,
        # SyntaxError, struct.error, DecompressionBombError, ...): all mean the same here.
        raise InvalidImageError(f"decode failed: {type(exc).__name__}") from None
