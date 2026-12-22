# Reproducing the detector evaluation (V6)

This guide covers how to measure the local YOLOX detector, how to reproduce the measurement and how to record it in `docs/model_card.md`. **No evaluation has been run yet.** The model is chosen and verified (OpenCV Zoo YOLOX-S, `docs/model_card.md`); a labelled set of photos is still missing (blocker B2).

## 1. Prerequisites

- **Model**
  - The approved ONNX file, installed with `python scripts/fetch_detector_model.py <folder>`, which verifies it and prints its SHA-256.
  - For another file, record its SHA-256, for example with `certutil -hashfile model.onnx SHA256` or `sha256sum`.
  - Never commit the file: `tests/architecture/test_vision_boundaries.py::test_no_model_file_is_in_the_repository` fails if a model file is added.
- **Photos**
  - A folder of JPEG or PNG photos, taken with the photographers' consent.
  - No faces, no ID or bank cards, no personal data.
  - Keep it outside the repository.
- **Environment:** the project's own environment. The tool adds no dependency and uses no network.

## 2. Labelling

Write a manifest (JSON):

```json
{
  "version": 1,
  "images": [
    {
      "file": "bag-01.jpg",
      "category": "bags",
      "objects": [
        {"label": "backpack", "box": {"x": 0.10, "y": 0.20, "width": 0.40, "height": 0.50}}
      ]
    }
  ]
}
```

**Paths**
- `file` is relative to the photo folder. Absolute paths, `..`, backslashes and drive letters are refused.

**Labels and categories**
- `label` must be a COCO label the detector can report. `person` is refused.
- `category` is optional. It is the FindBack category a person would choose for the photo.

**Boxes**
- A box is given as fractions of the image (0–1): left, top, width and height.
- Measure boxes on the photo as stored. The tool decodes the photo with the production decoder, which resizes it to at most 640 px. Fractions do not change with resizing.
- Label every visible COCO object, not only the main one: unlabelled objects count as false positives.

## 3. Running

```powershell
python -m uv run --no-sync python -m findback_backend.tools.evaluate_detector `
  --model D:\models\object_detection_yolox_2022nov.onnx --sha256 <pinned SHA-256> `
  --input-size 640 --manifest D:\eval\labels.json --photos D:\eval\photos --out D:\eval\report.json
```

**Options** (defaults match the app):

| Option | Default |
|---|---|
| `--min-confidence` | 0.35 |
| `--max-detections` | 10 |
| `--input-size` | 416 (YOLOX-Tiny). Use 640 for the approved YOLOX-S. It must be a multiple of 32. |
| `--iou` | 0.5 |

**The tool refuses to report when:**
- the model is missing, oversized or unreadable;
- its SHA-256 differs from `--sha256`;
- OpenCV cannot load it;
- detection is `unavailable` for any photo.

In these cases it exits with status 1 and writes no report.

## 4. The report

**Contents of the JSON report**
- `measuredAt` (UTC).
- `model`: the file name and SHA-256.
- `dataset`: the manifest name, and one SHA-256 over the manifest and every listed photo in order.
- `settings`.
- `environment`: Python, OpenCV and machine.
- `results`: the metrics of `docs/model_card.md` section 4, per label and overall, plus notes. A set under 100 photos or 100 labelled objects is flagged as small.

**When it can be reproduced:** a later run with the same model SHA-256, dataset SHA-256 and settings should give the same detections and metrics. Latency depends on the machine.

## 5. Recording

1. Keep `report.json` next to the evaluation set.
2. Copy its numbers into `docs/model_card.md` section 6, together with:
   - the model and dataset SHA-256;
   - the date;
   - the SHA-256 of the report file.
3. Do not round beyond what the report shows. Do not report a run that stopped with an error.

## 6. How the tool itself is tested

- `tests/backend/unit/vision/test_evaluation.py` checks every metric on hand-worked synthetic outputs.
- The same file covers manifest validation, the folder confinement, the refusals (wrong checksum, missing model, failing detector) and the command line.
- No test uses a real model. Their numbers are arithmetic checks, not results.
