"""The YOLOX detector and the checksum-verifying factory (architecture section 8.6, V2).

No model is used: a fake network returns synthetic YOLOX outputs built from boxes we
choose, so the decoding, thresholds, suppression and person handling are tested exactly.
These outputs say nothing about how well a real model detects anything.
"""

import hashlib
import logging
import math
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from findback_backend.settings import TEST_PROJECT_ID, Settings
from findback_backend.vision import factory
from findback_backend.vision.base import Inspection, ObjectDetector
from findback_backend.vision.factory import build_detector, load_onnx
from findback_backend.vision.null import NullDetector, NullReason
from findback_backend.vision.onnx_yolox import (
    PAD_VALUE,
    STRIDES,
    YOLOX_TINY_INPUT,
    FloatArray,
    OnnxYoloDetector,
    letterbox,
    tile_layout,
)
from findback_contracts.detections import UNAVAILABLE
from findback_contracts.enums import DetectionStatus, ItemCategory
from findback_contracts.limits import DETECTIONS_MAX

SIZE = YOLOX_TINY_INPUT
ROWS = sum((SIZE // s) ** 2 for s in STRIDES)
FIELDS = 85
PERSON, BACKPACK, UMBRELLA, CELL_PHONE, BOOK = 0, 24, 25, 67, 73
DIGEST = "0123456789abcdef" * 4


def blank() -> FloatArray:
    return np.zeros((1, ROWS, FIELDS), dtype=np.float32)


def put(
    output: FloatArray,
    *,
    box: tuple[float, float, float, float],
    cls: int,
    obj: float = 1.0,
    score: float = 0.9,
    stride: int = 32,
) -> None:
    """Write the raw row a YOLOX model would emit for ``box`` (x1, y1, x2, y2, input px)."""
    x1, y1, x2, y2 = box
    cx, cy, w, h = (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1
    gx, gy = int(cx // stride), int(cy // stride)
    side = SIZE // stride
    first = sum((SIZE // s) ** 2 for s in STRIDES[: STRIDES.index(stride)])
    row = output[0, first + gy * side + gx]
    row[:4] = (cx / stride - gx, cy / stride - gy, math.log(w / stride), math.log(h / stride))
    row[4] = obj
    row[5 + cls] = score


class FakeNet:
    def __init__(self, output: Any = None, error: Exception | None = None) -> None:
        self.output = blank() if output is None else output
        self.error = error
        self.inputs: list[FloatArray] = []

    def setInput(self, blob: FloatArray) -> None:  # noqa: N802 (OpenCV name)
        self.inputs.append(blob)

    def forward(self) -> FloatArray:
        if self.error is not None:
            raise self.error
        return self.output


class Clock:
    def __init__(self, *ticks: float) -> None:
        self.ticks = list(ticks)

    def __call__(self) -> float:
        return self.ticks.pop(0)


def detector(net: FakeNet, **options: Any) -> OnnxYoloDetector:
    values: dict[str, Any] = {
        "model_name": "yolox_tiny",
        "model_sha256": DIGEST,
        "min_confidence": 0.35,
        "clock": Clock(1.0, 1.0125),
    }
    return OnnxYoloDetector(net, **(values | options))


def square() -> Image.Image:
    return Image.new("RGB", (SIZE, SIZE), "white")


# --- Letterbox ---------------------------------------------------------------------


def test_letterbox_scales_to_fit_top_left_and_pads_with_grey() -> None:
    picture = Image.new("RGB", (832, 416), (255, 0, 0))
    blob, scale = letterbox(picture, SIZE)
    assert blob.shape == (1, 3, SIZE, SIZE)
    assert blob.dtype == np.float32
    assert scale == 0.5
    # BGR, 0-255, not normalised: red is the third channel.
    assert blob[0, :, 0, 0].tolist() == [0.0, 0.0, 255.0]
    assert blob[0, :, 207, 0].tolist() == [0.0, 0.0, 255.0]
    assert blob[0, :, 208, 0].tolist() == [PAD_VALUE] * 3
    assert blob[0, :, SIZE - 1, SIZE - 1].tolist() == [PAD_VALUE] * 3


def test_letterbox_accepts_any_mode_and_tiny_images() -> None:
    blob, scale = letterbox(Image.new("L", (1, 900), 0), SIZE)
    assert blob.shape == (1, 3, SIZE, SIZE)
    assert scale == pytest.approx(SIZE / 900)
    assert blob[0, :, 0, 0].tolist() == [0.0, 0.0, 0.0]


# --- Decoding ----------------------------------------------------------------------


def test_nothing_found_is_an_ok_result_with_no_objects() -> None:
    net = FakeNet()
    result = detector(net).detect(square())
    assert result.status is DetectionStatus.OK
    assert (result.model, result.model_sha256) == ("yolox_tiny", DIGEST[:12])
    assert result.latency_ms == 12  # from the injected clock
    assert result.objects == []
    assert result.suggested_category is None
    assert len(net.inputs) == 1


def test_a_backpack_is_decoded_to_a_normalised_box_with_its_category() -> None:
    output = blank()
    put(output, box=(104, 52, 312, 364), cls=BACKPACK, obj=0.9, score=0.8)
    result = detector(FakeNet(output)).detect(square())
    (found,) = result.objects
    assert found.label == "backpack"
    assert found.category_hint is ItemCategory.BAGS
    assert found.confidence == 0.72  # objectness x class score, two decimals
    assert found.box.x == pytest.approx(0.25, abs=1e-4)
    assert found.box.y == pytest.approx(0.125, abs=1e-4)
    assert found.box.width == pytest.approx(0.5, abs=1e-4)
    assert found.box.height == pytest.approx(0.75, abs=1e-4)
    assert result.suggested_category is ItemCategory.BAGS


@pytest.mark.parametrize("stride", STRIDES)
def test_every_stride_decodes_to_the_same_box(stride: int) -> None:
    output = blank()
    put(output, box=(40, 40, 120, 200), cls=BOOK, stride=stride)
    (found,) = detector(FakeNet(output)).detect(square()).objects
    assert (found.box.x * SIZE, found.box.y * SIZE) == pytest.approx((40, 40), abs=0.05)
    assert (found.box.width * SIZE, found.box.height * SIZE) == pytest.approx((80, 160), abs=0.05)


def test_boxes_are_mapped_back_through_the_letterbox_scale() -> None:
    output = blank()
    put(output, box=(0, 0, 208, 52), cls=CELL_PHONE)  # input pixels; the image is 2x
    picture = Image.new("RGB", (832, 416), "white")
    (found,) = detector(FakeNet(output)).detect(picture).objects
    assert (found.box.x, found.box.y) == pytest.approx((0.0, 0.0), abs=1e-4)
    # 208 input px = 416 of 832 image px; 52 input px = 104 of 416 image px.
    assert (found.box.width, found.box.height) == pytest.approx((0.5, 0.25), abs=1e-4)


def test_boxes_are_clipped_to_the_image_and_padding_only_boxes_are_dropped() -> None:
    output = blank()
    put(output, box=(-50, 10, 100, 60), cls=BOOK, score=0.9)
    put(output, box=(300, 250, 400, 400), cls=UMBRELLA, score=0.8)  # in the grey padding
    picture = Image.new("RGB", (416, 208), "white")
    result = detector(FakeNet(output)).detect(picture)
    (found,) = result.objects
    assert found.label == "book"
    assert found.box.x == 0.0
    assert found.box.width == pytest.approx(100 / 416, abs=1e-4)


def test_scores_below_the_threshold_are_dropped() -> None:
    output = blank()
    put(output, box=(10, 10, 100, 100), cls=BOOK, obj=0.5, score=0.6)  # 0.30
    put(output, box=(200, 200, 300, 300), cls=UMBRELLA, obj=0.6, score=0.6)  # 0.36
    result = detector(FakeNet(output)).detect(square())
    assert [found.label for found in result.objects] == ["umbrella"]
    stricter = detector(FakeNet(output), min_confidence=0.5).detect(square())
    assert stricter.objects == []


def test_suppression_is_per_class() -> None:
    output = blank()
    put(output, box=(100, 100, 300, 300), cls=BACKPACK, score=0.9, stride=32)
    put(output, box=(104, 104, 304, 304), cls=BACKPACK, score=0.7, stride=16)  # duplicate
    put(output, box=(102, 102, 302, 302), cls=UMBRELLA, score=0.6, stride=8)  # other class
    result = detector(FakeNet(output)).detect(square())
    assert [(o.label, o.confidence) for o in result.objects] == [
        ("backpack", 0.9),
        ("umbrella", 0.6),
    ]


def test_objects_are_sorted_by_confidence_and_capped() -> None:
    output = blank()
    for column, score in enumerate((0.5, 0.9, 0.7, 0.8)):
        put(output, box=(10 + column * 100, 10, 90 + column * 100, 90), cls=BOOK, score=score)
    result = detector(FakeNet(output), max_detections=3).detect(square())
    assert [o.confidence for o in result.objects] == [0.9, 0.8, 0.7]


def test_people_are_never_objects_and_are_reported_separately() -> None:
    output = blank()
    put(output, box=(10, 10, 200, 400), cls=PERSON, score=0.95)
    put(output, box=(220, 220, 320, 320), cls=CELL_PHONE, score=0.6)
    inspection = detector(FakeNet(output)).inspect(square())
    assert isinstance(inspection, Inspection)
    assert [o.label for o in inspection.result.objects] == ["cell phone"]
    (person,) = inspection.people
    assert person.width == pytest.approx(190 / SIZE, abs=1e-4)
    assert inspection.result.suggested_category is ItemCategory.ELECTRONICS


def test_people_do_not_use_up_the_object_cap() -> None:
    output = blank()
    put(output, box=(10, 10, 100, 100), cls=PERSON, score=0.99)
    put(output, box=(200, 200, 300, 300), cls=BOOK, score=0.5)
    inspection = detector(FakeNet(output), max_detections=1).inspect(square())
    assert [o.label for o in inspection.result.objects] == ["book"]
    assert len(inspection.people) == 1


def test_a_picture_of_only_a_person_reports_no_objects_and_no_category() -> None:
    output = blank()
    put(output, box=(10, 10, 200, 400), cls=PERSON)
    result = detector(FakeNet(output)).detect(square())
    assert result.status is DetectionStatus.OK
    assert result.objects == []
    assert result.suggested_category is None


def test_detect_is_the_inspection_result() -> None:
    output = blank()
    put(output, box=(10, 10, 100, 100), cls=BOOK)
    clock = Clock(0.0, 0.0, 0.0, 0.0)
    found = detector(FakeNet(output), clock=clock)
    assert found.detect(square()) == found.inspect(square()).result


def test_large_offsets_below_the_threshold_are_ignored() -> None:
    output = blank()
    put(output, box=(100, 100, 200, 200), cls=BOOK)
    output[0, 0, 0:2] = 150.0  # a background cell: its score is zero, so it is never read
    assert len(detector(FakeNet(output)).detect(square()).objects) == 1


@pytest.mark.parametrize("offset", [-0.5, 1.5, 8.0])
def test_plausible_centre_offsets_are_decoded(offset: float) -> None:
    output = blank()
    put(output, box=(100, 100, 200, 200), cls=BOOK)
    candidate = output[0, :, 4] > 0
    output[0, candidate, 0] = offset
    result = detector(FakeNet(output)).detect(square())
    assert result.status is DetectionStatus.OK
    assert len(result.objects) == 1


def test_huge_raw_sizes_do_not_overflow() -> None:
    output = blank()
    put(output, box=(100, 100, 200, 200), cls=BOOK)
    output[0, :, 2:4] = np.where(output[0, :, 4:5] > 0, 1e6, output[0, :, 2:4])
    (found,) = detector(FakeNet(output)).detect(square()).objects
    assert (found.box.x, found.box.y, found.box.width, found.box.height) == (0, 0, 1, 1)


# --- Failures ----------------------------------------------------------------------


def _non_finite() -> FloatArray:
    output = blank()
    output[0, 5, 0] = np.nan
    return output


def _already_decoded() -> FloatArray:
    """Rows from an export that decodes boxes itself: centres in input pixels."""
    output = blank()
    put(output, box=(100, 100, 200, 200), cls=BOOK)
    candidate = output[0, :, 4] > 0
    output[0, candidate, 0:2] = 150.0
    return output


def _over_one() -> FloatArray:
    output = blank()
    put(output, box=(10, 10, 100, 100), cls=BOOK, obj=2.0, score=1.0)
    return output


@pytest.mark.parametrize(
    "net",
    [
        FakeNet(np.zeros((1, ROWS, 84), dtype=np.float32)),
        FakeNet(np.zeros((ROWS, FIELDS), dtype=np.float32)),
        FakeNet(np.zeros((1, ROWS - 1, FIELDS), dtype=np.float32)),
        FakeNet(_non_finite()),
        FakeNet(_over_one()),
        FakeNet(_already_decoded()),
        FakeNet(error=cv2.error("layer not supported")),
        FakeNet(error=MemoryError()),
    ],
    ids=["classes", "batch", "rows", "nan", "over-one", "decoded", "opencv", "memory"],
)
def test_any_failure_is_unavailable_never_a_guess(
    net: FakeNet, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        inspection = detector(net, clock=Clock(0.0)).inspect(square())
    assert inspection.result is UNAVAILABLE
    assert inspection.people == ()
    assert caplog.messages[-1].startswith("object detection failed (")
    assert "layer not supported" not in caplog.text


@pytest.mark.parametrize("size", [0, -32, 400])
def test_the_input_size_must_fit_the_strides(size: int) -> None:
    with pytest.raises(ValueError, match="multiple of 32"):
        detector(FakeNet(), input_size=size)


def test_a_detector_with_another_input_size_uses_its_own_grid() -> None:
    output = np.zeros((1, sum((640 // s) ** 2 for s in STRIDES), FIELDS), dtype=np.float32)
    result = detector(FakeNet(output), input_size=640).detect(square())
    assert result.status is DetectionStatus.OK


def test_one_network_never_runs_two_passes_at_once() -> None:
    class SlowNet(FakeNet):
        active = 0
        overlapped = False

        def forward(self) -> FloatArray:
            SlowNet.active += 1
            SlowNet.overlapped |= SlowNet.active > 1
            time.sleep(0.01)
            SlowNet.active -= 1
            return super().forward()

    shared = detector(SlowNet(), clock=time.perf_counter)
    threads = [threading.Thread(target=shared.detect, args=(square(),)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not SlowNet.overlapped


# --- Factory -----------------------------------------------------------------------

BASE: dict[str, Any] = {
    "env": "test",
    "firebase_project_id": TEST_PROJECT_ID,
    "firestore_emulator_host": "127.0.0.1:8080",
    "firebase_auth_emulator_host": "127.0.0.1:9099",
}
MODEL_BYTES = b"pretend this is a verified YOLOX-Tiny export"
MODEL_SHA = hashlib.sha256(MODEL_BYTES).hexdigest()


def enabled(path: Path, sha: str = MODEL_SHA, **values: Any) -> Settings:
    return Settings.model_validate(
        BASE
        | {"detector_enabled": True, "detector_model_path": str(path)}
        | {"detector_model_sha256": sha}
        | values
    )


def _model(tmp_path: Path, data: bytes = MODEL_BYTES) -> Path:
    path = tmp_path / "yolox_tiny.onnx"
    path.write_bytes(data)
    return path


@pytest.mark.usefixtures("emulator_env")
def test_a_verified_model_is_loaded_from_the_hashed_bytes(tmp_path: Path) -> None:
    seen: list[bytes] = []

    def loader(data: bytes) -> FakeNet:
        seen.append(data)
        return FakeNet()

    built = build_detector(
        enabled(_model(tmp_path), detector_min_confidence=0.5, detector_max_detections=4),
        loader=loader,
    )
    assert isinstance(built, OnnxYoloDetector)
    assert isinstance(built, ObjectDetector)
    assert seen == [MODEL_BYTES]
    assert built.model_name == "yolox_tiny"
    result = built.detect(square())
    assert result.model_sha256 == MODEL_SHA[:12]
    assert result.status is DetectionStatus.OK


@pytest.mark.usefixtures("emulator_env")
@pytest.mark.parametrize(("size", "rows"), [(416, ROWS), (640, 8400)])
def test_the_configured_input_size_reaches_the_detector(
    tmp_path: Path, size: int, rows: int
) -> None:
    # YOLOX-S from the OpenCV Zoo is exported for 640x640: 80x80 + 40x40 + 20x20 cells.
    net = FakeNet(np.zeros((1, rows, FIELDS), dtype=np.float32))
    built = build_detector(
        enabled(_model(tmp_path), detector_input_size=size), loader=lambda _d: net
    )
    assert isinstance(built, OnnxYoloDetector)
    assert built.detect(square()).status is DetectionStatus.OK
    assert net.inputs[0].shape == (1, 3, size, size)


@pytest.mark.usefixtures("emulator_env")
def test_the_pinned_checksum_is_compared_case_insensitively(tmp_path: Path) -> None:
    built = build_detector(
        enabled(_model(tmp_path), sha=MODEL_SHA.upper()), loader=lambda _d: FakeNet()
    )
    assert isinstance(built, OnnxYoloDetector)


@pytest.mark.usefixtures("emulator_env")
def test_bytes_that_opencv_cannot_load_give_load_failed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    garbage = b"this is not an onnx file"
    with caplog.at_level(logging.WARNING):
        built = build_detector(
            enabled(_model(tmp_path, garbage), sha=hashlib.sha256(garbage).hexdigest())
        )
    assert isinstance(built, NullDetector)
    assert built.reason is NullReason.LOAD_FAILED
    assert built.detect(square()) is UNAVAILABLE
    assert "could not be loaded (error)" in caplog.text
    assert str(tmp_path) not in caplog.text


def test_the_real_loader_uses_opencv_dnn() -> None:
    with pytest.raises(cv2.error):
        load_onnx(b"\x00\x01")


@pytest.mark.usefixtures("emulator_env")
def test_an_oversized_model_is_never_hashed_or_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(factory, "MODEL_MAX_BYTES", len(MODEL_BYTES) - 1)
    built = build_detector(enabled(_model(tmp_path)), loader=lambda _d: FakeNet())
    assert isinstance(built, NullDetector)
    assert built.reason is NullReason.MODEL_UNREADABLE


@pytest.mark.usefixtures("emulator_env")
def test_an_unreadable_model_gives_model_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("denied")

    path = _model(tmp_path)
    monkeypatch.setattr(Path, "open", refuse)
    built = build_detector(enabled(path), loader=lambda _d: FakeNet())
    assert isinstance(built, NullDetector)
    assert built.reason is NullReason.MODEL_UNREADABLE


@pytest.mark.usefixtures("emulator_env")
def test_a_model_exactly_at_the_size_limit_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(factory, "MODEL_MAX_BYTES", len(MODEL_BYTES))
    built = build_detector(enabled(_model(tmp_path)), loader=lambda _d: FakeNet())
    assert isinstance(built, OnnxYoloDetector)


@pytest.mark.usefixtures("emulator_env")
def test_a_file_named_only_by_its_suffix_still_gets_a_model_name(tmp_path: Path) -> None:
    path = tmp_path / ".onnx"
    path.write_bytes(MODEL_BYTES)
    built = build_detector(enabled(path), loader=lambda _d: FakeNet())
    assert isinstance(built, OnnxYoloDetector)
    assert built.model_name == ".onnx"


def test_the_number_of_person_boxes_is_capped() -> None:
    output = blank()
    for row in range(6):
        for column in range(5):
            box = (column * 64 + 5, row * 64 + 5, column * 64 + 55, row * 64 + 55)
            put(output, box=box, cls=PERSON, score=0.9 - (row * 5 + column) / 100)
    assert len(detector(FakeNet(output)).inspect(square()).people) == DETECTIONS_MAX


# --- Tiles -------------------------------------------------------------------------


class TileNet:
    """Answers each pass (the whole photo, then the tiles) with its own output."""

    def __init__(self, *outputs: FloatArray) -> None:
        self.outputs = list(outputs)
        self.passes = 0

    def setInput(self, blob: FloatArray) -> None:  # noqa: N802 (OpenCV name)
        assert blob.shape == (1, 3, SIZE, SIZE)

    def forward(self) -> FloatArray:
        self.passes += 1
        return self.outputs.pop(0)


def seen(
    box: tuple[float, float, float, float], cls: int = CELL_PHONE, score: float = 0.9
) -> FloatArray:
    output = blank()
    put(output, box=box, cls=cls, score=score)
    return output


def tiled(net: TileNet) -> OnnxYoloDetector:
    options: dict[str, Any] = {"model_name": "m", "model_sha256": DIGEST, "min_confidence": 0.35}
    return OnnxYoloDetector(net, tiles=2, **options)


@pytest.mark.parametrize("size", [(1280, 960), (333, 1001), (2, 2)])
def test_tiles_cover_the_whole_photo_and_stay_inside(size: tuple[int, int]) -> None:
    width, height = size
    covered = np.zeros((height, width), dtype=bool)
    tiles = tile_layout(width, height, 2)
    assert len(tiles) == 4
    for tile in tiles:
        assert min(tile.left, tile.top) >= 0
        assert tile.left + tile.width <= width
        assert tile.top + tile.height <= height
        covered[tile.top : tile.top + tile.height, tile.left : tile.left + tile.width] = True
    assert covered.all()


def test_an_object_seen_only_in_a_tile_is_mapped_back_to_the_photo() -> None:
    photo = Image.new("RGB", (SIZE * 2, SIZE * 2), "white")
    last = tile_layout(photo.width, photo.height, 2)[3]
    scale = last.width / SIZE
    net = TileNet(blank(), blank(), blank(), blank(), seen((100, 120, 140, 200)))
    (found,) = tiled(net).detect(photo).objects
    assert net.passes == 5
    assert (found.id, found.label) == ("d1", "cell phone")
    assert found.box.x == pytest.approx((last.left + 100 * scale) / photo.width, abs=0.002)
    assert found.box.y == pytest.approx((last.top + 120 * scale) / photo.height, abs=0.002)
    assert found.box.width == pytest.approx(40 * scale / photo.width, abs=0.002)


def test_an_object_cut_by_a_tile_border_or_seen_twice_is_reported_once() -> None:
    photo = Image.new("RGB", (SIZE * 2, SIZE * 2), "white")
    first = tile_layout(photo.width, photo.height, 2)[0]
    scale = first.width / SIZE
    whole = (100 * scale / 2, 100 * scale / 2, 200 * scale / 2, 200 * scale / 2)
    net = TileNet(
        seen(whole),
        seen((100, 100, 200, 200)),  # the same phone, in the first tile
        seen((0, 100, 60, 200)),  # a piece, cut by the second tile's left border
        blank(),
        blank(),
    )
    assert len(tiled(net).detect(photo).objects) == 1


def test_a_tile_needs_a_surer_answer_than_the_whole_photo() -> None:
    photo = Image.new("RGB", (SIZE * 2, SIZE * 2), "white")
    box = (100.0, 100.0, 200.0, 200.0)
    weak = TileNet(blank(), seen(box, score=0.45), blank(), blank(), blank())
    assert tiled(weak).detect(photo).objects == []
    whole = TileNet(seen(box, score=0.45), blank(), blank(), blank(), blank())
    assert len(tiled(whole).detect(photo).objects) == 1


def test_a_detector_without_person_support_reports_no_people() -> None:
    inspection = NullDetector(NullReason.DISABLED).inspect(square())
    assert inspection == Inspection(UNAVAILABLE)
    assert inspection.people == ()


# --- A real OpenCV network ---------------------------------------------------------
# A hand-encoded ONNX graph (Identity on a float tensor of shape 1x3x416x416). It shows
# that the loader and the detector work with a real ``cv2.dnn.Net``; it is not a detector.


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _field(number: int, payload: bytes | int) -> bytes:
    if isinstance(payload, int):
        return _varint(number << 3) + _varint(payload)
    return _varint(number << 3 | 2) + _varint(len(payload)) + payload


def _tensor_info(name: str) -> bytes:
    dims = b"".join(_field(1, _field(1, size)) for size in (1, 3, SIZE, SIZE))
    tensor = _field(1, 1) + _field(2, dims)  # FLOAT, shape
    return _field(1, name.encode()) + _field(2, _field(1, tensor))


def identity_onnx() -> bytes:
    node = _field(1, b"x") + _field(2, b"y") + _field(4, b"Identity")
    graph = (
        _field(1, node)
        + _field(2, b"g")
        + _field(11, _tensor_info("x"))
        + _field(12, _tensor_info("y"))
    )
    return _field(1, 7) + _field(7, graph) + _field(8, _field(2, 13))


def test_the_real_loader_loads_a_valid_onnx_graph_into_opencv() -> None:
    net = load_onnx(identity_onnx())
    blob, _ = letterbox(square(), SIZE)
    net.setInput(blob)
    assert np.asarray(net.forward()).shape == (1, 3, SIZE, SIZE)


@pytest.mark.usefixtures("emulator_env")
def test_a_real_network_with_the_wrong_outputs_is_unavailable(tmp_path: Path) -> None:
    data = identity_onnx()
    built = build_detector(enabled(_model(tmp_path, data), sha=hashlib.sha256(data).hexdigest()))
    assert isinstance(built, OnnxYoloDetector)  # verified and loaded by the real loader
    assert built.detect(square()) is UNAVAILABLE  # but not a YOLOX output
