"""Decoding untrusted uploads (imaging/decode.py, architecture section 8.4)."""

import io
import struct
import zlib
from typing import Any

import pytest
from PIL import Image, PngImagePlugin

from findback_backend.imaging import decode
from findback_backend.imaging.decode import InvalidImageError, decode_photo, fitted_size
from tests.fakes.images import encoded, photo

RED, BLUE = (220, 20, 20), (20, 20, 220)


def near(pixel: Any, colour: tuple[int, int, int], tolerance: int = 30) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(pixel, colour, strict=True))


def png_header(width: int, height: int) -> bytes:
    """A PNG that only claims its size: the pixels are missing."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", b"") + chunk(b"IEND", b"")


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_accepted_formats_are_resized_to_640(fmt: str) -> None:
    image = decode_photo(encoded(photo(1600, 1200), fmt))
    assert (image.mode, image.size) == ("RGB", (640, 480))


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((640, 640), (640, 640)),
        ((100, 50), (100, 50)),  # never enlarged
        ((641, 100), (640, 100)),
        ((500, 1000), (320, 640)),
        ((5000, 1), (640, 1)),
    ],
)
def test_fitted_size(size: tuple[int, int], expected: tuple[int, int]) -> None:
    assert fitted_size(*size) == expected


@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF", "PPM"])
def test_other_formats_are_refused_whatever_they_claim(fmt: str) -> None:
    with pytest.raises(InvalidImageError):
        decode_photo(encoded(photo(50, 50), fmt))


@pytest.mark.parametrize("data", [b"", b"not an image", b"\xff\xd8\xff", b"RIFF\0\0\0\0WEBP"])
def test_garbage_is_refused(data: bytes) -> None:
    with pytest.raises(InvalidImageError):
        decode_photo(data)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_truncated_images_are_refused(fmt: str) -> None:
    data = encoded(photo(400, 300), fmt)
    with pytest.raises(InvalidImageError):
        decode_photo(data[: len(data) // 2])


def test_pixel_cap_is_checked_before_decoding() -> None:
    with pytest.raises(InvalidImageError, match="too many pixels"):
        decode_photo(png_header(10_000, 5_001))
    with pytest.raises(InvalidImageError):  # Pillow's own bomb limits
        decode_photo(png_header(60_000, 60_000))
    # Exactly 50 million is allowed, so this one fails on its missing pixels instead.
    with pytest.raises(InvalidImageError, match="decode failed"):
        decode_photo(png_header(10_000, 5_000))


def test_running_out_of_memory_is_not_called_a_bad_image(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_memory(_data: bytes, _limit: int) -> Image.Image:
        raise MemoryError

    monkeypatch.setattr(decode, "_decode", no_memory)
    with pytest.raises(MemoryError):
        decode_photo(b"x")


# Where the red (stored top-left) corner must end up for each EXIF orientation.
@pytest.mark.parametrize(
    ("orientation", "corner", "swapped"),
    [
        (1, "top-left", False),
        (2, "top-right", False),
        (3, "bottom-right", False),
        (4, "bottom-left", False),
        (5, "top-left", True),
        (6, "top-right", True),
        (7, "bottom-right", True),
        (8, "bottom-left", True),
        (99, "top-left", False),  # unknown values are ignored
    ],
)
def test_exif_orientation_is_applied(orientation: int, corner: str, swapped: bool) -> None:
    source = Image.new("RGB", (200, 100), BLUE)
    source.paste(RED, (0, 0, 50, 50))
    exif = Image.Exif()
    exif[0x0112] = orientation
    image = decode_photo(encoded(source, "JPEG", exif=exif))
    assert image.size == ((100, 200) if swapped else (200, 100))
    right, bottom = image.width - 10, image.height - 10
    corners = {
        "top-left": (10, 10),
        "top-right": (right, 10),
        "bottom-left": (10, bottom),
        "bottom-right": (right, bottom),
    }
    for name, position in corners.items():
        assert near(image.getpixel(position), RED if name == corner else BLUE), name


def test_no_metadata_survives_decoding() -> None:
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    exif.get_ifd(0x8825)[1] = "N"
    jpeg = encoded(photo(100, 80), "JPEG", exif=exif, comment=b"secret", icc_profile=b"profile")
    text = PngImagePlugin.PngInfo()
    text.add_text("Author", "secret")
    png = encoded(photo(100, 80), "PNG", pnginfo=text)
    for data in (jpeg, png):
        image = decode_photo(data)
        assert image.info == {}
        assert dict(image.getexif()) == {}


def test_transparent_areas_turn_white_and_hide_their_colour() -> None:
    source = Image.new("RGBA", (40, 40), (*RED, 0))  # fully transparent red
    source.paste((*BLUE, 255), (0, 0, 20, 40))
    image = decode_photo(encoded(source, "PNG"))
    assert near(image.getpixel((5, 20)), BLUE)
    assert image.getpixel((35, 20)) == (255, 255, 255)


def test_palette_transparency_turns_white() -> None:
    source = Image.new("P", (20, 20), 0)
    source.putpalette([*RED, *BLUE])
    source.paste(1, (0, 0, 10, 20))
    image = decode_photo(encoded(source, "PNG", transparency=0))
    assert near(image.getpixel((2, 10)), BLUE)
    assert image.getpixel((18, 10)) == (255, 255, 255)


@pytest.mark.parametrize("mode", ["L", "1", "P", "LA"])
def test_other_png_modes_become_rgb(mode: str) -> None:
    assert decode_photo(encoded(photo(60, 40).convert(mode), "PNG")).mode == "RGB"


def test_cmyk_jpeg_becomes_rgb() -> None:
    source = Image.new("RGB", (40, 40), RED).convert("CMYK")
    assert near(decode_photo(encoded(source, "JPEG")).getpixel((20, 20)), RED)


def test_sixteen_bit_greyscale_is_scaled_not_clipped() -> None:
    source = Image.new("I;16", (30, 30), 0x8000)
    assert near(decode_photo(encoded(source, "PNG")).getpixel((10, 10)), (128, 128, 128), 2)


def test_first_picture_of_a_phone_multi_picture_jpeg_is_used() -> None:
    buffer = io.BytesIO()
    first, second = Image.new("RGB", (64, 64), RED), Image.new("RGB", (64, 64), BLUE)
    first.save(buffer, "MPO", save_all=True, append_images=[second])
    assert near(decode_photo(buffer.getvalue()).getpixel((30, 30)), RED)
