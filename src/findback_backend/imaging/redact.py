"""Blur the regions the user marked as private.

The original used a fixed 16 px blur. Here the radius grows with the region, so a large
face is as unreadable as a small number (Phase 7 decision), and never drops below 16 px.
Each region is blurred on its own, without its surroundings.
"""

from collections.abc import Iterable
from typing import Final, NamedTuple

from PIL import Image, ImageFilter

MIN_BLUR_RADIUS: Final = 16.0
BLUR_FRACTION: Final = 0.25  # of the region's longer side
TINT: Final = (15, 23, 42)  # as in the original
TINT_OPACITY: Final = 0.14


class Box(NamedTuple):
    """A rectangle in image pixels."""

    x: int
    y: int
    width: int
    height: int


class RegionOutsideImageError(Exception):
    """A region does not touch the image. Ignoring it could publish what it should hide."""


def clamp(box: Box, size: tuple[int, int]) -> Box | None:
    """The part of ``box`` inside an image of ``size``, or None if there is none."""
    left, top = max(0, box.x), max(0, box.y)
    right, bottom = min(size[0], box.x + box.width), min(size[1], box.y + box.height)
    if right <= left or bottom <= top:
        return None
    return Box(left, top, right - left, bottom - top)


def blur_radius(box: Box) -> float:
    return max(MIN_BLUR_RADIUS, BLUR_FRACTION * max(box.width, box.height))


def blur_regions(image: Image.Image, regions: Iterable[Box]) -> Image.Image:
    """A copy of ``image`` with every region blurred and tinted."""
    result = image.copy()
    for region in regions:
        box = clamp(region, result.size)
        if box is None:
            raise RegionOutsideImageError
        area = (box.x, box.y, box.x + box.width, box.y + box.height)
        blurred = result.crop(area).filter(ImageFilter.GaussianBlur(blur_radius(box)))
        tint = Image.new("RGB", blurred.size, TINT)
        result.paste(Image.blend(blurred, tint, TINT_OPACITY), area)
    return result
