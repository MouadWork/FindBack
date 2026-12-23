# Reproducing the detector evaluation (V6)

This guide covers how to measure the local YOLOX detector, how to reproduce the measurement and how to record it in `docs/model_card.md`.

**Measured on 2026-12-23 on 70 public COCO photos** (section 0). There is still no labelled set of real lost-item photos (blocker B2), so sections 2 to 5 remain the procedure for that.

## 0. Repeating the measurement of 2026-12-23

The labels and the reports are in [evaluation/detection](../evaluation/detection/README.md); the photos are not. In PowerShell, from the project folder, with `PYTHONPATH=src`:

```powershell
# 1. Download the 70 photos named in the manifest, outside the repository (about 12 MB)
$photos = "D:\eval\coco"; New-Item -ItemType Directory -Force $photos | Out-Null
(Get-Content evaluation\detection\manifest.json -Raw | ConvertFrom-Json).images | ForEach-Object {
  Invoke-WebRequest "http://images.cocodataset.org/val2017/$($_.file)" -OutFile "$photos\$($_.file)" }

# 2. Measure (about 90 seconds with the default settings)
python -m findback_backend.tools.evaluate_detector `
  --model D:\models\object_detection_yolox_2022nov.onnx `
  --sha256 c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063 `
  --input-size 640 --manifest evaluation\detection\manifest.json --photos $photos --out D:\eval\report.json
```

| Report | Extra options | Precision | Recall | mAP@0.5 | Found, of 1,093 |
|---|---|---|---|---|---|
| `before.json` (settings until 2026-12-23) | `--tiles 1 --min-confidence 0.35 --max-detections 10` | 0.766 | 0.380 | 0.377 | 415 |
| `default.json` (now) | none | 0.640 | 0.492 | 0.442 | 538 |
| `small-server.json` (Render Blueprint) | `--tiles 1` | 0.659 | 0.459 | 0.411 | 502 |
| `input-416.json` | `--tiles 1 --input-size 416` | 0.650 | 0.338 | 0.306 | 369 |
| `input-960.json` | `--tiles 1 --input-size 960` | 0.611 | 0.503 | 0.438 | 550 |

The default and the small-server settings were run twice, the second time on the final code, with identical figures. The dataset's SHA-256 in each report is `97e4effb...2a55`; a different value means different photos or labels.

**How to read it.** These are crowded scenes with small and partly hidden objects, not photos of one item. COCO photos are about 640 px wide, so they cannot show what the tiles gain on a large phone photo, where FindBack now detects on up to 1,280 px. YOLOX was trained on COCO's *train* photos, so results on other photos may be lower. Time per photo is in the reports, but several runs shared the computer.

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
| `--min-confidence` | 0.30 |
| `--max-detections` | 25 |
| `--tiles` | 2: the whole photo and a 2 x 2 grid of overlapping parts. 1: the whole photo only |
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
