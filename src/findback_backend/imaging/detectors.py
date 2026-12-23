"""Suggested private regions: faces, QR codes and barcodes, card-shaped rectangles.

**Advisory only** (architecture section 8.4): a suggestion never approves or blocks a
photo, and an empty list does not mean the photo is safe. The detectors are classic
OpenCV ones whose data ships with the package, so nothing is downloaded.
"""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final, Literal

import cv2
import numpy as np
from PIL import Image

from findback_backend.imaging.redact import Box, clamp
from findback_contracts.limits import PHOTO_REGIONS_MAX

logger = logging.getLogger("findback.imaging")

type Gray = np.ndarray[Any, np.dtype[np.uint8]]

PADDING: Final = 0.1  # of the region's size, on every side
MIN_FACE: Final = 24  # pixels
CASCADE: Final = Path(cv2.__file__).parent / "data" / "haarcascade_frontalface_default.xml"
BARCODE_ZOOM: Final = 2
# ISO ID-1 cards are 1.59:1; the range leaves room for perspective.
CARD_RATIO: Final = (1.3, 1.95)
CARD_AREA: Final = (0.03, 0.9)  # of the whole image
SAME_REGION_OVERLAP: Final = 0.7
FRAME_MARGIN: Final = 6  # pixels


def _faces(gray: Gray) -> list[Box]:
    # A classifier is not safe to share between threads, so each call loads its own.
    cascade = cv2.CascadeClassifier(str(CASCADE))
    found = cascade.detectMultiScale(
        cv2.equalizeHist(gray), scaleFactor=1.1, minNeighbors=5, minSize=(MIN_FACE, MIN_FACE)
    )
    return [Box(int(x), int(y), int(w), int(h)) for x, y, w, h in found]


def _around(points: Any) -> Box:
    corners = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    left, top = np.floor(corners.min(axis=0))
    right, bottom = np.ceil(corners.max(axis=0))
    return Box(int(left), int(top), int(right - left), int(bottom - top))


def _qr_codes(gray: Gray) -> list[Box]:
    found, points = cv2.QRCodeDetector().detectMulti(gray)
    return [_around(corners) for corners in points] if found else []


def _barcodes(gray: Gray) -> list[Box]:
    # The detector misses ordinary barcodes at 640 px but finds them at twice the size.
    enlarged = cv2.resize(gray, None, fx=BARCODE_ZOOM, fy=BARCODE_ZOOM)
    found, points = cv2.barcode.BarcodeDetector().detectMulti(enlarged)
    return [_around(corners / BARCODE_ZOOM) for corners in points] if found else []


def _is_frame(box: Box, width: int, height: int) -> bool:
    """Whether the box is the picture's own edge: it touches at least three of its sides."""
    sides = (
        box.x <= FRAME_MARGIN,
        box.y <= FRAME_MARGIN,
        box.x + box.width >= width - FRAME_MARGIN,
        box.y + box.height >= height - FRAME_MARGIN,
    )
    return sum(sides) >= 3


def _cards(gray: Gray) -> list[Box]:
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cards: list[Box] = []
    for contour in contours:
        share = cv2.contourArea(contour) / gray.size
        if not CARD_AREA[0] <= share <= CARD_AREA[1]:
            continue
        corners = cv2.approxPolyDP(contour, 0.03 * cv2.arcLength(contour, True), True)
        if len(corners) != 4 or not cv2.isContourConvex(corners):
            continue
        sides = cv2.minAreaRect(contour)[1]
        if CARD_RATIO[0] <= max(sides) / min(sides) <= CARD_RATIO[1]:
            box = _around(corners)
            if not _is_frame(box, gray.shape[1], gray.shape[0]):
                cards.append(box)
    return cards


type RegionKind = Literal["person", "face", "code", "card"]

DETECTORS: tuple[tuple[RegionKind, Callable[[Gray], list[Box]]], ...] = (
    ("face", _faces),
    ("code", _qr_codes),
    ("code", _barcodes),
    ("card", _cards),
)


def _padded(box: Box, size: tuple[int, int]) -> Box | None:
    dx, dy = round(box.width * PADDING), round(box.height * PADDING)
    grown = Box(box.x - dx, box.y - dy, box.width + 2 * dx, box.height + 2 * dy)
    return clamp(grown, size)


def same_region(a: Box, b: Box, overlap: float = SAME_REGION_OVERLAP) -> bool:
    """Whether two boxes mark the same thing (intersection over union)."""
    width = min(a.x + a.width, b.x + b.width) - max(a.x, b.x)
    height = min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    if width <= 0 or height <= 0:
        return False
    shared = width * height
    return shared / (a.width * a.height + b.width * b.height - shared) >= overlap


def suggest_regions(image: Image.Image) -> list[tuple[RegionKind, Box]]:
    """Up to ``PHOTO_REGIONS_MAX`` padded boxes inside ``image`` (RGB), and what each may be."""
    gray: Gray = np.asarray(image.convert("L"), dtype=np.uint8)
    regions: list[tuple[RegionKind, Box]] = []
    for kind, detect in DETECTORS:
        try:
            found = detect(gray)
        except cv2.error:
            # Advice only: the user reviews the photo either way.
            logger.warning("detector %s failed", detect.__name__)
            continue
        for box in found:
            padded = _padded(box, image.size)
            if padded is not None and not any(same_region(padded, kept) for _, kept in regions):
                regions.append((kind, padded))
    return regions[:PHOTO_REGIONS_MAX]
