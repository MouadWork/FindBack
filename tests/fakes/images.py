"""Synthetic pictures for the image tests. No real photo is ever used."""

import io
from typing import Any

import numpy as np
from PIL import Image


def photo(width: int = 320, height: int = 240) -> Image.Image:
    """A smooth colour gradient with some structure."""
    x = np.linspace(0, 255, width)[None, :].repeat(height, 0)
    y = np.linspace(0, 255, height)[:, None].repeat(width, 1)
    return Image.fromarray(np.stack([x, y, 255 - x], axis=2).astype(np.uint8), "RGB")


def noise(width: int, height: int) -> Image.Image:
    """Random pixels: the hardest case for JPEG, and full of detail to destroy."""
    pixels = np.random.default_rng(7).integers(0, 256, (height, width, 3), dtype=np.uint8)
    return Image.fromarray(pixels, "RGB")


def encoded(image: Image.Image, fmt: str = "JPEG", **options: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **options)
    return buffer.getvalue()
