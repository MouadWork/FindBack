"""Evaluate a local YOLOX model on labelled photos (architecture section 8.6, milestone V6).

    python -m findback_backend.tools.evaluate_detector --model MODEL.onnx --sha256 HEX \\
        --manifest labels.json --photos PHOTO_DIR --out report.json

Offline and local: the model is read from disk, checked against the pinned SHA-256 and
run on the CPU; nothing is downloaded and no network is used. Photos are decoded with the
production decoder, so the detector sees what it sees in the app. The report says which
model, which photos and which settings produced it. If detection is unavailable (no
model, wrong checksum, load failure) the tool exits with an error and writes no report:
a number is only ever written after it was measured.
"""

import argparse
import datetime
import hashlib
import json
import platform
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
from PIL import Image

from findback_backend.imaging.decode import DETAIL_DIMENSION, decode_photo
from findback_backend.settings import (
    DETECTOR_MIN_CONFIDENCE_DEFAULT,
    DETECTOR_TILES_DEFAULT,
    DETECTOR_TILES_MAX,
)
from findback_backend.vision.evaluation import (
    DEFAULT_IOU,
    EvaluationError,
    LabelledImage,
    folder_loader,
    parse_manifest,
    run,
    score,
)
from findback_backend.vision.factory import NetLoader, detector_from_file, load_onnx
from findback_backend.vision.null import NullDetector
from findback_backend.vision.onnx_yolox import YOLOX_TINY_INPUT
from findback_contracts.limits import DETECTIONS_MAX


def _decode(data: bytes) -> Image.Image:
    """The copy the app gives to its detector."""
    return decode_photo(data, DETAIL_DIMENSION)


def _input_size(text: str) -> int:
    size = int(text)
    if size <= 0 or size % 32:
        raise argparse.ArgumentTypeError("the input size must be a positive multiple of 32")
    return size


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", type=Path, required=True, help="the ONNX model file")
    parser.add_argument("--sha256", required=True, help="the model's pinned SHA-256")
    parser.add_argument("--manifest", type=Path, required=True, help="labels (JSON)")
    parser.add_argument("--photos", type=Path, required=True, help="folder of the photos")
    parser.add_argument("--out", type=Path, required=True, help="where to write the report")
    parser.add_argument("--min-confidence", type=float, default=DETECTOR_MIN_CONFIDENCE_DEFAULT)
    parser.add_argument("--max-detections", type=int, default=DETECTIONS_MAX)
    parser.add_argument(
        "--input-size", type=_input_size, default=YOLOX_TINY_INPUT, help="416 (Tiny), 640 (S)"
    )
    parser.add_argument(
        "--tiles",
        type=int,
        choices=range(1, DETECTOR_TILES_MAX + 1),
        default=DETECTOR_TILES_DEFAULT,
        help="1: the whole photo only; 2: also 2 x 2 overlapping tiles (the app's default)",
    )
    parser.add_argument("--iou", type=float, default=DEFAULT_IOU)
    return parser.parse_args(argv)


def dataset_digest(manifest: bytes, photos: Path, images: Sequence[LabelledImage]) -> str:
    """One SHA-256 over the manifest and every listed photo, in manifest order."""
    digest = hashlib.sha256(manifest)
    for image in images:
        digest.update(image.file.encode())
        digest.update(hashlib.sha256((photos / image.file).read_bytes()).digest())
    return digest.hexdigest()


def evaluate(argv: Sequence[str] | None = None, *, loader: NetLoader = load_onnx) -> dict[str, Any]:
    """Run the evaluation and return the report. Raises ``EvaluationError``."""
    args = _arguments(argv)
    detector = detector_from_file(
        args.model,
        args.sha256.strip().lower(),
        min_confidence=args.min_confidence,
        max_detections=args.max_detections,
        input_size=args.input_size,
        tiles=args.tiles,
        loader=loader,
    )
    if isinstance(detector, NullDetector):
        raise EvaluationError(f"the model cannot be used ({detector.reason.value})")
    manifest = args.manifest.read_bytes()
    images = parse_manifest(manifest.decode("utf-8"))
    cases = run(detector, images, folder_loader(args.photos, _decode))
    report = score(cases, args.iou).as_dict()
    return {
        "measuredAt": datetime.datetime.now(tz=datetime.UTC).isoformat(timespec="seconds"),
        "model": {"file": args.model.name, "sha256": args.sha256.strip().lower()},
        "dataset": {
            "manifest": args.manifest.name,
            "sha256": dataset_digest(manifest, args.photos.resolve(), images),
        },
        "settings": {
            "minConfidence": args.min_confidence,
            "maxDetections": args.max_detections,
            "inputSize": args.input_size,
            "tiles": args.tiles,
            "iouThreshold": args.iou,
        },
        "environment": {
            "python": platform.python_version(),
            "opencv": cv2.__version__,
            "machine": platform.machine(),
        },
        "results": report,
    }


def main(argv: Sequence[str] | None = None, *, loader: NetLoader = load_onnx) -> int:
    try:
        report = evaluate(argv, loader=loader)
    except (EvaluationError, OSError, UnicodeDecodeError) as error:
        print(f"evaluation stopped: {error}", file=sys.stderr)
        return 1
    out = _arguments(argv).out
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"report written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
