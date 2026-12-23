"""Suggested regions (imaging/detectors.py). Advisory only, drawn pictures only."""

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from findback_backend.imaging import detectors
from findback_backend.imaging.detectors import CASCADE
from findback_backend.imaging.redact import Box
from findback_contracts.limits import PHOTO_REGIONS_MAX
from tests.fakes.images import photo


def suggest_regions(image: Image.Image) -> list[Box]:
    return [box for _, box in detectors.suggest_regions(image)]


def kinds(image: Image.Image) -> set[str]:
    return {kind for kind, _ in detectors.suggest_regions(image)}


def covers(region: Box, inner: Box) -> bool:
    return (
        region.x <= inner.x
        and region.y <= inner.y
        and region.x + region.width >= inner.x + inner.width
        and region.y + region.height >= inner.y + inner.height
    )


def qr_picture() -> tuple[Image.Image, Box]:
    code = cv2.QRCodeEncoder.create().encode("https://example.invalid/findback")
    size = code.shape[0] * 6
    big = cv2.resize(code, (size, size), interpolation=cv2.INTER_NEAREST)
    canvas = Image.new("RGB", (500, 400), "white")
    canvas.paste(Image.fromarray(big), (150, 80))
    return canvas, Box(150, 80, size, size)


def ean13_picture() -> tuple[Image.Image, Box]:
    digits, parity = "4006381333931", "LGLLGG"  # the parity pattern of a leading 4
    left = "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011"
    l_codes = left.split()
    r_codes = ["".join("10"[int(bit)] for bit in code) for code in l_codes]
    g_codes = [code[::-1] for code in r_codes]
    bits = "101"
    for digit, kind in zip(digits[1:7], parity, strict=True):
        bits += (l_codes if kind == "L" else g_codes)[int(digit)]
    bits += "01010" + "".join(r_codes[int(digit)] for digit in digits[7:]) + "101"
    canvas = Image.new("RGB", (500, 300), "white")
    draw = ImageDraw.Draw(canvas)
    for index, bit in enumerate(bits):
        if bit == "1":
            draw.rectangle((100 + 3 * index, 80, 102 + 3 * index, 200), fill="black")
    return canvas, Box(100, 80, 3 * len(bits), 120)


def test_face_model_ships_with_the_package() -> None:
    assert CASCADE.is_file()
    assert not cv2.CascadeClassifier(str(CASCADE)).empty()


def test_qr_code_is_suggested() -> None:
    picture, code = qr_picture()
    assert any(covers(region, code) for region in suggest_regions(picture))
    assert "code" in kinds(picture)


def test_barcode_is_suggested() -> None:
    picture, code = ean13_picture()
    middle = Box(code.x + 40, code.y + 40, code.width - 80, 20)
    assert any(covers(region, middle) for region in suggest_regions(picture))


@pytest.mark.parametrize("turned", [0, 12])
def test_card_shape_is_suggested(turned: int) -> None:
    picture = Image.new("RGB", (640, 480), (70, 60, 50))
    card = Image.new("RGB", (640, 480), (70, 60, 50))
    ImageDraw.Draw(card).rectangle((160, 140, 160 + 318, 140 + 200), fill=(225, 230, 235))
    picture = card.rotate(turned, fillcolor=(70, 60, 50))
    regions = suggest_regions(picture)
    assert any(covers(region, Box(200, 170, 230, 130)) for region in regions)
    assert len(regions) == 1  # inner and outer edge of one card count once
    assert kinds(picture) == {"card"}


def test_the_edge_of_the_picture_itself_is_not_a_card() -> None:
    """A plain border inside the photo's own edge used to mark the whole photo."""
    framed = Image.new("RGB", (640, 420), (70, 60, 50))
    ImageDraw.Draw(framed).rectangle((3, 3, 636, 360), fill=(225, 230, 235))
    assert suggest_regions(framed) == []


def test_squares_and_tiny_rectangles_are_not_cards() -> None:
    picture = Image.new("RGB", (640, 480), "black")
    draw = ImageDraw.Draw(picture)
    draw.rectangle((50, 50, 250, 250), fill="white")
    draw.rectangle((400, 50, 432, 70), fill="white")
    draw.ellipse((350, 200, 600, 360), fill="white")
    assert suggest_regions(picture) == []


def test_plain_pictures_have_no_suggestions() -> None:
    assert suggest_regions(photo(640, 480)) == []
    for size in ((1, 1), (640, 1), (1, 640), (3, 3)):
        assert suggest_regions(Image.new("RGB", size, "white")) == []


def test_face_boxes_are_padded_and_kept_inside(monkeypatch: pytest.MonkeyPatch) -> None:
    class Cascade:
        def __init__(self, path: str) -> None:
            assert path == str(CASCADE)

        def detectMultiScale(self, gray: object, **_options: object) -> object:  # noqa: N802
            del gray
            return np.array([[0, 10, 50, 50], [100, 100, 60, 60], [102, 101, 60, 60]])

    monkeypatch.setattr(cv2, "CascadeClassifier", Cascade)
    regions = suggest_regions(Image.new("RGB", (300, 300), "white"))
    assert regions == [Box(0, 5, 55, 60), Box(94, 94, 72, 72)]  # the near-duplicate is dropped


def test_number_of_suggestions_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    many = [Box(10 * i, 10 * j, 5, 5) for i in range(10) for j in range(10)]
    monkeypatch.setattr(detectors, "DETECTORS", (("card", lambda _gray: many),))
    assert len(suggest_regions(photo())) == PHOTO_REGIONS_MAX


def test_a_failing_detector_does_not_stop_the_others(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_gray: object) -> list[Box]:
        raise cv2.error("internal detail")

    def working(_gray: object) -> list[Box]:
        return [Box(10, 10, 20, 20)]

    monkeypatch.setattr(detectors, "DETECTORS", (("face", broken), ("code", working)))
    assert suggest_regions(photo()) == [Box(8, 8, 24, 24)]
    assert "detector broken failed" in caplog.text
    assert "internal detail" not in caplog.text
