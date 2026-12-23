"""Detector evaluation (architecture section 8.6, V6): metrics, manifest and runner.

Every detector output here is synthetic and chosen by hand, so each expected number can be
worked out on paper. None of it says anything about how well a real model detects.
"""

import io
import json
import runpy
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from findback_backend.imaging.decode import decode_photo
from findback_backend.tools import evaluate_detector
from findback_backend.vision.chosen import iou
from findback_backend.vision.evaluation import (
    Case,
    EvaluationError,
    LabelledImage,
    Prediction,
    Truth,
    average_precision,
    folder_loader,
    parse_manifest,
    run,
    score,
)
from findback_contracts.detections import UNAVAILABLE, DetectionBox
from findback_contracts.enums import ItemCategory
from tests.backend.unit.vision.test_onnx_yolox import (
    BACKPACK,
    FIELDS,
    SIZE,
    FakeNet,
    blank,
    put,
)
from tests.fakes.detectors import FOUND, ScriptedDetector


def box(x: float, y: float, width: float, height: float) -> DetectionBox:
    return DetectionBox(x=x, y=y, width=width, height=height)


LEFT = box(0.0, 0.0, 0.5, 0.5)
RIGHT = box(0.5, 0.5, 0.5, 0.5)


def case(
    truths: Sequence[Truth],
    predictions: Sequence[Prediction],
    *,
    category: ItemCategory | None = None,
    suggested: ItemCategory | None = None,
    latency: int = 10,
    name: str = "a.jpg",
) -> Case:
    return Case(
        LabelledImage(name, tuple(truths), category), tuple(predictions), suggested, latency
    )


# --- geometry and AP ---------------------------------------------------------------------


def test_iou() -> None:
    assert iou(LEFT, LEFT) == pytest.approx(1.0)
    assert iou(LEFT, RIGHT) == 0.0
    assert iou(box(0, 0, 0.5, 0.5), box(0.25, 0, 0.5, 0.5)) == pytest.approx(1 / 3)


def test_average_precision_on_paper() -> None:
    assert average_precision([True, True], 2) == pytest.approx(1.0)
    assert average_precision([False, True], 1) == pytest.approx(0.5)
    # hits T F T with 2 truths: recall .5 at p 1, recall 1 at p 2/3 -> .5 + .5 * 2/3
    assert average_precision([True, False, True], 2) == pytest.approx(0.5 + 1 / 3)
    assert average_precision([True], 4) == pytest.approx(0.25)  # recall never passes 1/4
    assert average_precision([], 3) == 0.0
    assert average_precision([False], 0) is None


def test_the_precision_envelope_is_used() -> None:
    # F T T with 2 truths: points (0,0) (.5,.5) (1,2/3); the envelope lifts .5 to 2/3.
    assert average_precision([False, True, True], 2) == pytest.approx(2 / 3)


# --- scoring -----------------------------------------------------------------------------


def test_a_perfect_detector_scores_one() -> None:
    report = score(
        [
            case(
                [Truth("backpack", LEFT)],
                [Prediction("backpack", 0.9, LEFT)],
                category=ItemCategory.BAGS,
                suggested=ItemCategory.BAGS,
            )
        ]
    )
    assert (report.precision, report.recall, report.mean_average_precision) == (1.0, 1.0, 1.0)
    assert (report.category_cases, report.category_correct) == (1, 1)


def test_wrong_label_wrong_place_and_duplicates_are_false_positives() -> None:
    report = score(
        [
            case(
                [Truth("backpack", LEFT)],
                [
                    Prediction("backpack", 0.9, LEFT),
                    Prediction("backpack", 0.8, LEFT),  # duplicate: the truth is used
                    Prediction("umbrella", 0.7, LEFT),  # wrong label
                    Prediction("backpack", 0.6, RIGHT),  # wrong place
                ],
            )
        ]
    )
    assert report.labels["backpack"].true_positives == 1
    assert report.labels["backpack"].predictions == 3
    assert report.labels["umbrella"].average_precision is None  # no ground truth
    assert report.mean_average_precision == pytest.approx(1.0)  # only labels with truth
    assert report.precision == pytest.approx(1 / 4)
    assert report.recall == 1.0


def test_matching_is_per_image_and_by_falling_confidence() -> None:
    report = score(
        [
            case([Truth("book", LEFT)], [Prediction("book", 0.4, LEFT)], name="1.jpg"),
            case([], [Prediction("book", 0.9, LEFT)], name="2.jpg"),  # nothing to match
        ]
    )
    # Ranked: 0.9 miss, 0.4 hit -> AP 0.5.
    assert report.labels["book"].average_precision == pytest.approx(0.5)
    assert (report.truths, report.predictions, report.true_positives) == (1, 2, 1)


def test_missed_objects_lower_recall() -> None:
    report = score([case([Truth("book", LEFT), Truth("book", RIGHT)], [])])
    assert report.recall == 0.0
    assert report.precision is None  # nothing was predicted
    assert report.labels["book"].average_precision == 0.0


def test_the_iou_threshold_decides_a_hit() -> None:
    shifted = box(0.25, 0.0, 0.5, 0.5)  # IoU 1/3 with LEFT
    cases = [case([Truth("book", LEFT)], [Prediction("book", 0.9, shifted)])]
    assert score(cases).true_positives == 0
    assert score(cases, 0.3).true_positives == 1
    with pytest.raises(EvaluationError):
        score(cases, 0.0)


def test_category_accuracy_counts_only_photos_with_an_expected_category() -> None:
    report = score(
        [
            case([], [], category=ItemCategory.BAGS, suggested=ItemCategory.BAGS, name="1"),
            case([], [], category=ItemCategory.KEYS, suggested=None, name="2"),
            case([], [], suggested=ItemCategory.BOOKS, name="3"),
        ]
    )
    assert (report.category_cases, report.category_correct) == (2, 1)
    assert report.as_dict()["categoryAccuracy"] == 0.5


def test_latency_median_and_p95() -> None:
    cases = [case([], [], latency=ms, name=str(ms)) for ms in (5, 1, 3, 100)]
    report = score(cases)
    assert report.latency_ms_median == 4.0
    assert report.latency_ms_p95 == 100.0
    odd = score(cases[:3])
    assert (odd.latency_ms_median, odd.latency_ms_p95) == (3.0, 5.0)


def test_an_empty_run_reports_no_numbers() -> None:
    report = score([])
    assert report.as_dict()["precision"] is None
    assert report.mean_average_precision is None
    assert report.latency_ms_median is None
    assert report.latency_ms_p95 is None


def test_small_samples_are_flagged() -> None:
    assert any("Small sample" in note for note in score([case([], [])]).notes)
    many = [case([Truth("book", LEFT)], [], name=str(n)) for n in range(100)]
    assert not any("Small sample" in note for note in score(many).notes)


# --- manifest ----------------------------------------------------------------------------


def manifest(*images: object, version: int = 1) -> str:
    return json.dumps({"version": version, "images": list(images)})


GOOD = {
    "file": "bag.jpg",
    "category": "bags",
    "objects": [{"label": "backpack", "box": {"x": 0.1, "y": 0.1, "width": 0.5, "height": 0.5}}],
}


def test_a_manifest_is_parsed() -> None:
    (image,) = parse_manifest(manifest(GOOD))
    assert image.file == "bag.jpg"
    assert image.category is ItemCategory.BAGS
    assert image.truths == (Truth("backpack", box(0.1, 0.1, 0.5, 0.5)),)
    (plain,) = parse_manifest(manifest({"file": "x.jpg"}))
    assert (plain.truths, plain.category) == ((), None)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("{", "not valid JSON"),
        (manifest(GOOD, version=2), "version"),
        ('{"version": 1, "images": []}', "no images"),
        (manifest(GOOD, GOOD), "listed twice"),
        (manifest("bag.jpg"), "JSON object"),
        (manifest({"file": ""}), "file name"),
        (manifest({"file": "../secret.jpg"}), "inside the photo folder"),
        (manifest({"file": "/etc/x.jpg"}), "inside the photo folder"),
        (manifest({"file": "C:/x.jpg"}), "inside the photo folder"),
        (manifest({"file": "a\\b.jpg"}), "inside the photo folder"),
        (manifest({"file": "x.jpg", "objects": {}}), "must be a list"),
        (manifest({"file": "x.jpg", "objects": ["backpack"]}), "JSON object"),
        (manifest({"file": "x.jpg", "objects": [{"label": "person"}]}), "people"),
        (manifest({"file": "x.jpg", "objects": [{"label": "wallet"}]}), "not a label"),
        (manifest({"file": "x.jpg", "objects": [{"label": "book", "box": {}}]}), "within 0-1"),
        (manifest({"file": "x.jpg", "category": "pets"}), "unknown category"),
    ],
)
def test_bad_manifests_are_refused(text: str, message: str) -> None:
    with pytest.raises(EvaluationError, match=message):
        parse_manifest(text)


# --- running a detector ------------------------------------------------------------------


def test_run_collects_what_the_detector_reports() -> None:
    images = parse_manifest(manifest(GOOD))
    seen: list[str] = []

    def load(name: str) -> Image.Image:
        seen.append(name)
        return Image.new("RGB", (32, 32))

    (found,) = run(ScriptedDetector(FOUND), images, load)
    assert seen == ["bag.jpg"]
    assert found.predictions == (Prediction("backpack", 0.81, FOUND.objects[0].box),)
    assert (found.suggested, found.latency_ms) == (ItemCategory.BAGS, 7)


def test_an_unavailable_detection_stops_the_evaluation() -> None:
    images = parse_manifest(manifest(GOOD))
    with pytest.raises(EvaluationError, match=r"unavailable for bag\.jpg"):
        run(ScriptedDetector(UNAVAILABLE), images, lambda _: Image.new("RGB", (8, 8)))


def _jpeg(path: Path, size: int = SIZE) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), "white").save(buffer, format="JPEG")
    path.write_bytes(buffer.getvalue())


def test_the_folder_loader_stays_in_its_folder(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    _jpeg(photos / "a.jpg")
    _jpeg(tmp_path / "outside.jpg")
    load = folder_loader(photos, decode_photo)
    assert load("a.jpg").size[0] > 0
    for name in ("../outside.jpg", "missing.jpg"):
        with pytest.raises(EvaluationError, match="not found"):
            load(name)


# --- command line ------------------------------------------------------------------------


MODEL = b"pretend this is a verified YOLOX-Tiny export"


@pytest.fixture
def workspace(tmp_path: Path) -> dict[str, Path]:
    photos = tmp_path / "photos"
    photos.mkdir()
    _jpeg(photos / "bag.jpg")
    model = tmp_path / "yolox_tiny.onnx"
    model.write_bytes(MODEL)
    labels = tmp_path / "labels.json"
    truth = {"x": 0.25, "y": 0.125, "width": 0.5, "height": 0.75}
    entry = {
        "file": "bag.jpg",
        "category": "bags",
        "objects": [{"label": "backpack", "box": truth}],
    }
    labels.write_text(manifest(entry), encoding="utf-8")
    return {"photos": photos, "model": model, "labels": labels, "out": tmp_path / "r.json"}


def argv(paths: dict[str, Path], sha: str | None = None) -> list[str]:
    import hashlib

    return [
        "--model", str(paths["model"]),
        "--sha256", sha or hashlib.sha256(MODEL).hexdigest().upper(),
        "--manifest", str(paths["labels"]),
        "--photos", str(paths["photos"]),
        "--out", str(paths["out"]),
    ]  # fmt: skip


def backpack_net(_: bytes) -> FakeNet:
    output = blank()
    put(output, box=(104, 52, 312, 364), cls=BACKPACK, obj=0.9, score=0.8)
    return FakeNet(output)


def test_the_tool_reports_what_it_measured(workspace: dict[str, Path]) -> None:
    # One look: the fake network would give the same answer again for each part of the photo.
    report = evaluate_detector.evaluate([*argv(workspace), "--tiles", "1"], loader=backpack_net)
    results = report["results"]
    assert (results["truePositives"], results["precision"], results["recall"]) == (1, 1.0, 1.0)
    assert results["categoryAccuracy"] == 1.0
    assert report["model"] == {"file": "yolox_tiny.onnx", "sha256": argv(workspace)[3].lower()}
    assert len(report["dataset"]["sha256"]) == 64
    assert report["settings"] == {
        "minConfidence": 0.3,
        "maxDetections": 25,
        "inputSize": 416,
        "tiles": 1,
        "iouThreshold": 0.5,
    }
    assert set(report["environment"]) == {"python", "opencv", "machine"}


def test_the_input_size_is_used_and_reported(workspace: dict[str, Path]) -> None:
    net = FakeNet(np.zeros((1, 8400, FIELDS), dtype=np.float32))
    report = evaluate_detector.evaluate(
        [*argv(workspace), "--input-size", "640"], loader=lambda _: net
    )
    assert report["settings"]["inputSize"] == 640
    assert net.inputs[0].shape == (1, 3, 640, 640)


@pytest.mark.parametrize("size", ["0", "600", "-32", "large"])
def test_an_unusable_input_size_is_refused(
    workspace: dict[str, Path], size: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        evaluate_detector.evaluate([*argv(workspace), "--input-size", size], loader=backpack_net)
    assert stopped.value.code == 2
    assert "--input-size" in capsys.readouterr().err
    assert not workspace["out"].exists()


def test_the_dataset_digest_changes_with_any_photo(workspace: dict[str, Path]) -> None:
    first = evaluate_detector.evaluate(argv(workspace), loader=backpack_net)
    _jpeg(workspace["photos"] / "bag.jpg", size=SIZE // 2)
    second = evaluate_detector.evaluate(argv(workspace), loader=backpack_net)
    assert first["dataset"]["sha256"] != second["dataset"]["sha256"]


def test_a_wrong_checksum_writes_no_report(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert evaluate_detector.main(argv(workspace, sha="0" * 64)) == 1
    assert "checksum_mismatch" in capsys.readouterr().err
    assert not workspace["out"].exists()


def test_a_missing_model_writes_no_report(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    workspace["model"].unlink()
    assert evaluate_detector.main(argv(workspace)) == 1
    assert "model_missing" in capsys.readouterr().err


def test_a_detector_that_fails_on_a_photo_writes_no_report(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    failing = FakeNet(error=ValueError("broken graph"))
    assert evaluate_detector.main(argv(workspace), loader=lambda _: failing) == 1
    assert "unavailable for bag.jpg" in capsys.readouterr().err
    assert not workspace["out"].exists()


def test_the_command_line_writes_the_report(
    workspace: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import findback_backend.vision.factory as factory

    monkeypatch.setattr(factory, "load_onnx", backpack_net)
    monkeypatch.setattr(sys, "argv", ["evaluate_detector", *argv(workspace)])
    # Run it fresh as ``python -m`` does, so it binds the patched loader.
    monkeypatch.delitem(sys.modules, "findback_backend.tools.evaluate_detector")
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("findback_backend.tools.evaluate_detector", run_name="__main__")
    assert stopped.value.code == 0
    written = json.loads(workspace["out"].read_text(encoding="utf-8"))
    assert written["results"]["truePositives"] == 1
