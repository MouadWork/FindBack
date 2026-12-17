# Model card: local object detection (YOLOX-Tiny)

Architecture §8.6 (amendment Y1), milestone V6.

**Status: no model is installed and nothing has been measured.** The weights have not been downloaded. The licence review is done (`docs/yolox_licence_review.md`), but the download decision is still open (blocker B1 in `docs/implementation_progress.md`). Every result field below says **Not measured**. Fill it in only from a report written by `findback_backend.tools.evaluate_detector` (see `docs/detector_evaluation.md`), and keep that report with the card.

Detection is off by default (`FINDBACK_DETECTOR_ENABLED=false`). With it off, every workflow
works: the browser run of 2026-12-17 (`docs/browser_test_plan.md`, W-4 and W-5) showed no
outlines, no "Detected" text and no "Use detected category" button. Diagnostics reads "No
verified detection model can run on this server".

## 1. Model details

| Field | Value |
|---|---|
| Family and variant | YOLOX, variant YOLOX-Tiny (amendment Y1) |
| Task | Object detection over the 80 COCO classes |
| Input | 416 × 416 BGR, top-left letterbox padded with 114, values 0–255 (`src/findback_backend/vision/onnx_yolox.py`) |
| Output used | Raw grid output over strides 8, 16 and 32. Score = objectness × class score. Class-aware NMS at IoU 0.45. |
| Runtime | OpenCV DNN (`cv2.dnn.readNetFromONNX`), local CPU. No new dependency. |
| File format | ONNX. The path comes from `FINDBACK_DETECTOR_MODEL_PATH`. The SHA-256 is pinned in `FINDBACK_DETECTOR_MODEL_SHA256` and checked before loading. |
| Version and checksum | Candidate: `yolox_tiny.onnx` from release `0.1.1rc0` (20,219,662 bytes). The authors publish no checksum, so the SHA-256 is computed and pinned after the one approved download (`docs/yolox_licence_review.md`). |
| Code licence | Apache-2.0, verified at the source on 2026-12-17 ("Copyright (c) 2021-2022 Megvii Inc."). |
| Weights licence | **Unresolved.** The authors make no statement, and upstream issues #1865 and #1915, which ask exactly this, have no maintainer answer (checked 2026-12-17). It is not assumed to follow the code's Apache-2.0 licence. The options are in `docs/yolox_licence_review.md`, section 3 (B1). |
| Training data | COCO, as used by the YOLOX authors. The annotations are CC BY 4.0 (attribute COCO); the images fall under Flickr's terms. FindBack did no training or fine-tuning. |
| Excluded alternatives | AGPL or GPL models, for example the Ultralytics family (§8.6). |

## 2. Intended use

**In scope**
- Suggesting a category while someone reports an item.
- Outlining objects on an item photo, shown as hints.
- Giving weak hints to the matching task (M5).
- Turning person boxes into advisory blur suggestions on the original photo during the photo check.

**Out of scope**
- Proving that two posts show the same item, or who owns an item.
- Approving a photo or a claim. "Detection must never silently become approval": every suggestion needs a person to act on it.
- Identifying people. Person boxes are never stored or reported as objects.
- Detecting ID or bank cards. YOLOX does not close the gap of §8.4.

## 3. Factors and known limitations

- **Label coverage.** COCO lacks many campus belongings: keys, wallets, ID cards, earbuds, glasses, chargers and jewellery. Among clothing it has only "tie".
- **Domain shift.** COCO photos differ from phone photos of lost items, which are often close-ups on desks or floors.
- **Calibration.** Confidence scores are not calibrated probabilities. The app shows them rounded and labelled as hints.
- **Input.** The detector sees the photo after the production decoder has resized it, at most 640 px.
- **Threshold.** 0.35 by default (`FINDBACK_DETECTOR_MIN_CONFIDENCE`). It was not tuned on FindBack data.

## 4. Metrics

All metrics are computed by `src/findback_backend/vision/evaluation.py`.

| Metric | Definition |
|---|---|
| Per-label AP | All-point interpolated average precision at IoU 0.5. Each prediction is matched, by falling confidence, to the best unused ground-truth box with the same label in the same photo. |
| mAP@0.5 | Mean AP over labels with at least one ground-truth box |
| Precision and recall | Over the detections reported at the app's threshold |
| Category accuracy | Photos whose suggested category equals the labelled one, over photos that have a labelled category |
| Latency | Median and 95th percentile (nearest rank) of the detector's own timing, in ms, on the evaluation machine |

## 5. Evaluation data

**None exists** (blocker B2, decision D6). A labelled set of campus photos must be collected with the photographers' consent. Photos must contain no people's faces and no ID or bank cards. Then label it as described in `docs/detector_evaluation.md`.

## 6. Results

| Metric | Value |
|---|---|
| mAP@0.5 | Not measured |
| Precision / recall at 0.35 | Not measured |
| Category accuracy | Not measured |
| Latency median / p95 | Not measured |
| Evaluation set | Not measured (no set exists) |
| Report file and its SHA-256 | Not measured |

## 7. Ethical and privacy considerations

**Data handling**
- Inference runs on the server's CPU only. The image never leaves the machine, and the vision package cannot import network or AI code (`tests/architecture/test_vision_boundaries.py`).
- Originals are never stored. Stored detections come only from the approved, blurred thumbnail, and the server detects them again itself.
- A client can never send a detection: no request model accepts one.

**Over-trust**
- The app says "hints only" next to outlines and chips.
- The category is changed only when the user presses "Use detected category".

## 8. How to update this card

1. Resolve B1: confirm the licences, get download approval and pin the checksum.
2. Collect and label the evaluation set (B2).
3. Run the tool and keep the JSON report.
4. Copy its numbers into section 6, together with the model SHA-256, the dataset SHA-256 and the date. Copy them unrounded beyond what the report shows. Do not add numbers from any other source.
