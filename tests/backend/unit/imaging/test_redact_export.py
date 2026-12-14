"""Blurring and JPEG export (imaging/redact.py, imaging/export.py)."""

import io

import numpy as np
import pytest
from PIL import Image

from findback_backend.imaging.export import (
    MAX_THUMBNAIL_BYTES,
    QUALITIES,
    ThumbnailTooLargeError,
    export_jpeg,
)
from findback_backend.imaging.redact import (
    Box,
    RegionOutsideImageError,
    blur_radius,
    blur_regions,
    clamp,
)
from findback_contracts.items import validate_thumbnail
from findback_contracts.limits import THUMBNAIL_MAX_CHARS
from tests.fakes.images import noise, photo


def detail(image: Image.Image, box: Box) -> float:
    """How much the pixels of a region still differ from each other."""
    area = np.asarray(image)[box.y : box.y + box.height, box.x : box.x + box.width]
    return float(area.std(axis=(0, 1)).max())


def stripes(width: int, height: int, period: int) -> Image.Image:
    """Black and white bars, like large print: harder to hide than noise."""
    row = ((np.arange(width) // period) % 2 * 255).astype(np.uint8)
    return Image.fromarray(np.repeat(row[None, :], height, 0)).convert("RGB")


def test_only_the_marked_region_changes() -> None:
    source = noise(300, 200)
    box = Box(50, 40, 100, 80)
    result = blur_regions(source, [box])
    before, after = np.asarray(source).copy(), np.asarray(result).copy()
    assert detail(source, box) > 60
    assert detail(result, box) < 5
    before[40:120, 50:150] = after[40:120, 50:150] = 0
    assert (before == after).all()


@pytest.mark.parametrize("size", [40, 120, 300, 600])
def test_blur_grows_with_the_region(size: int) -> None:
    """Bars a tenth of the region wide are gone at every size, not only in small regions."""
    source = stripes(size, size, size // 10)
    blurred = blur_regions(source, [Box(0, 0, size, size)])

    def bars_left(image: Image.Image) -> float:
        line = np.asarray(image)[size // 2, :, 0].astype(float)
        spectrum = np.abs(np.fft.rfft((line - line.mean()) * np.hanning(size)))
        return float(spectrum[5])  # ten bars are five periods

    assert bars_left(blurred) < 0.005 * bars_left(source)
    # What remains is one smooth slope between the two edges: no bar can be counted.
    line = np.asarray(blurred)[size // 2, :, 0].astype(int)
    assert (np.diff(line) >= 0).all()


def test_blur_radius_has_a_floor_and_follows_the_longer_side() -> None:
    assert blur_radius(Box(0, 0, 10, 10)) == 16
    assert blur_radius(Box(0, 0, 400, 20)) == 100
    assert blur_radius(Box(0, 0, 20, 400)) == 100


def test_region_is_tinted() -> None:
    white = Image.new("RGB", (60, 60), "white")
    pixel = np.asarray(blur_regions(white, [Box(0, 0, 30, 60)]))[30, 10]
    assert pixel.tolist() == pytest.approx([221, 222, 225], abs=2)


def test_regions_are_clamped_to_the_image() -> None:
    assert clamp(Box(-5, -5, 20, 20), (100, 50)) == Box(0, 0, 15, 15)
    assert clamp(Box(90, 40, 50, 50), (100, 50)) == Box(90, 40, 10, 10)
    assert clamp(Box(100, 0, 5, 5), (100, 50)) is None
    assert clamp(Box(0, 50, 5, 5), (100, 50)) is None
    result = blur_regions(noise(100, 50), [Box(90, 40, 500, 500)])
    assert detail(result, Box(90, 40, 10, 10)) < 12


def test_a_region_outside_the_image_is_an_error_not_ignored() -> None:
    with pytest.raises(RegionOutsideImageError):
        blur_regions(photo(100, 50), [Box(0, 0, 5, 5), Box(100, 0, 5, 5)])


def test_tiny_and_overlapping_regions_work() -> None:
    source = noise(80, 80)
    regions = [Box(0, 0, 1, 1), Box(79, 0, 1, 80), Box(10, 10, 40, 40), Box(30, 30, 40, 40)]
    result = blur_regions(source, regions)
    for box in regions[2:]:
        assert detail(result, box) < 20


def test_no_regions_gives_an_equal_copy_and_the_source_is_untouched() -> None:
    source = noise(50, 50)
    original = source.tobytes()
    assert blur_regions(source, []).tobytes() == original
    blur_regions(source, [Box(0, 0, 50, 50)])
    assert source.tobytes() == original


def test_export_is_a_clean_jpeg() -> None:
    image = photo(640, 480)
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    image.info.update(comment=b"secret", exif=exif.tobytes(), icc_profile=b"secret", dpi=(1, 1))
    data = export_jpeg(image)
    assert b"secret" not in data.lower()
    assert b"Exif" not in data
    with Image.open(io.BytesIO(data)) as result:
        assert (result.format, result.size, result.mode) == ("JPEG", (640, 480), "RGB")
        assert "comment" not in result.info
        assert dict(result.getexif()) == {}


def test_worst_case_photo_fits_the_item_limit() -> None:
    data = export_jpeg(noise(640, 640))
    assert len(data) <= MAX_THUMBNAIL_BYTES
    longest = "data:image/jpeg;base64," + "A" * (4 * ((MAX_THUMBNAIL_BYTES + 2) // 3))
    assert len(validate_thumbnail(longest)) <= THUMBNAIL_MAX_CHARS


def test_quality_is_lowered_only_as_far_as_needed() -> None:
    image = noise(200, 200)
    best = export_jpeg(image)
    smaller = export_jpeg(image, max_bytes=len(best) - 1)
    smallest = export_jpeg(image, max_bytes=len(best) // 2 + 2000)
    assert len(best) > len(smaller) >= len(smallest)
    with pytest.raises(ThumbnailTooLargeError):
        export_jpeg(image, max_bytes=1000)
    assert (QUALITIES[0], QUALITIES[-1]) == (78, 35)
    assert list(QUALITIES) == sorted(QUALITIES, reverse=True)
