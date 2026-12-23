# Model card: local object detection (YOLOX-S, OpenCV Zoo)

Architecture §8.6 (amendment Y1), milestones V0 and V6.

**Status (2026-12-23).** The owner chose the OpenCV Zoo export of YOLOX-S (option E in `docs/yolox_licence_review.md`, section 6). It was downloaded once to a folder outside the repository, and its SHA-256 matches the published value. It loads and runs through FindBack's decoder (section 6a). Its accuracy was measured on 70 public COCO photos (section 6c). **It has not been measured on FindBack data**: there is still no labelled set of real lost-item photos (B2), so section 6b says **Not measured**.

Detection is **off by default** in a development setup (`FINDBACK_DETECTOR_ENABLED=false`) and on in the production container. With it off, every workflow works and Diagnostics reads "No verified detection model can run on this server".

**Operational checks (2026-12-18, Phase 13, live on loopback; `docs/phase13_acceptance_report.md`).** These show the integration behaves safely, not that the model is accurate:
- **Real file:** 35,858,002 bytes; SHA-256 matched the pinned value. On the hiker photo it reported "backpack" (0.41, hint Bags) and turned the person into a blur suggestion, never an object. Approve stayed disabled until the user ticked the review box.
- **Corrupted copy:** a file with changed bytes was refused ("checksum does not match the pinned value"). Detection was `unavailable` and the photo check still answered.
- **Startup only:** the model is read, hashed and loaded once, at startup. Diagnostics report that detector and never load a file themselves (D13). If the file changes while the backend runs, the change takes effect at the next restart.

## 1. Model details

| Field | Value |
|---|---|
| Family and variant | YOLOX, variant **YOLOX-S**, as exported to ONNX by the OpenCV Zoo |
| Task | Object detection over the 80 COCO classes |
| File | `object_detection_yolox_2022nov.onnx`, **35,858,002 bytes**, SHA-256 `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063` (published by the OpenCV Zoo; matched on download) |
| Source | `https://huggingface.co/opencv/object_detection_yolox` (the OpenCV Zoo). Contributed by Sri Siddarth Chakaravarthy (GSoC 2022, OpenCV); weights credited to `github.com/Megvii-BaseDetection/YOLOX` |
| Input | **640 × 640** (`FINDBACK_DETECTOR_INPUT_SIZE=640`) BGR, top-left letterbox padded with 114, values 0–255 (`src/findback_backend/vision/onnx_yolox.py`) |
| Output used | Raw grid output, 8,400 rows over strides 8, 16 and 32 (confirmed on the real file). Score = objectness × class score. Class-aware NMS at IoU 0.45 (the OpenCV demo uses 0.5). |
| Looks per photo | With `FINDBACK_DETECTOR_TILES=2` (default) the whole photo and a 2 × 2 grid of parts that overlap by 20%. A part needs 0.15 more confidence, a box cut by an inner edge is dropped, and repeats are merged (`_without_repeats`). With 1, the whole photo only |
| Runtime | OpenCV DNN (`cv2.dnn.readNetFromONNX`), local CPU. No new dependency. |
| Integrity | The app loads the file only from `FINDBACK_DETECTOR_MODEL_PATH`, after its SHA-256 matches `FINDBACK_DETECTOR_MODEL_SHA256`, and only from the bytes it hashed. |
| Installation | Manual, once: `python scripts/fetch_detector_model.py <folder outside the repository>`. It verifies size and SHA-256 before the file is put in place and prints the `.env` lines. The app never downloads anything. |
| Licence stated by the publisher | The OpenCV Zoo model card says "All files in this directory are licensed under Apache 2.0 License". Its `LICENSE` file is the Apache License 2.0 with "Copyright (c) 2021-2022 Megvii Inc." |
| Licence chain | The weights were trained by Megvii. Megvii has not itself stated a licence for its released weights (upstream issues #1865 and #1915 are unanswered). FindBack relies on the OpenCV Zoo's Apache 2.0 statement for this file. See `docs/yolox_licence_review.md`, section 6. This is a summary, not legal advice. |
| Training data | COCO, as used by the YOLOX authors. The annotations are CC BY 4.0; the images fall under Flickr's terms. FindBack did no training or fine-tuning. |
| Attribution | YOLOX by Megvii Inc. (Ge et al., 2021); ONNX export by the OpenCV Zoo; COCO (Lin et al., 2014), annotations CC BY 4.0. |
| Publisher's accuracy figure | AP 0.405 and AP50 0.593 on COCO val2017, as stated by the OpenCV Zoo. Not a FindBack measurement. |
| Excluded alternatives | AGPL or GPL models, for example the Ultralytics family (§8.6). The official YOLOX-Tiny release (weights licence unresolved, no checksum). |

## 2. Intended use

**In scope**
- Suggesting a category while someone reports an item.
- Outlining objects on an item photo, shown as hints.
- Giving weak hints to the matching task (M5).
- Turning person boxes into advisory blur suggestions on the original photo during the photo check.

**Out of scope**
- Proving that two posts show the same item, or who owns an item.
- Approving a photo, a report or a claim. "Detection must never silently become approval": every suggestion needs a person to act on it.
- Identifying people. Person boxes are never stored or reported as objects.
- Detecting ID or bank cards. YOLOX does not close the gap of §8.4.

## 3. Factors and known limitations

- **Label coverage.** COCO lacks many belongings: keys, wallets, ID cards, earbuds, glasses, chargers and jewellery. Among clothing it has only "tie". Headphones are not a COCO class (section 6a shows what happens).
- **Domain shift.** COCO photos differ from phone photos of lost items, which are often close-ups on desks or floors.
- **Calibration.** Confidence scores are not calibrated probabilities. The app shows them rounded and labelled as hints.
- **Input.** During the photo check the detector sees the photo at up to 1,280 px, so that each part fills the 640 × 640 network input. On the published thumbnail it sees 640 px.
- **Threshold.** 0.30 by default (`FINDBACK_DETECTOR_MIN_CONFIDENCE`), and at most 25 objects. Chosen on the COCO photos of section 6c, not on FindBack data. It favours finding more objects over fewer wrong ones, because the user picks one.
- **Speed.** YOLOX-S is about 3.5 times the size of YOLOX-Tiny. On a laptop CPU one look took about 0.3 seconds and the default five looks about 1.1 seconds (medians, section 6c). On a free host with a tenth of a CPU, one look takes an estimated 14 seconds ([deployment.md](deployment.md)).

## 4. Metrics

All metrics are computed by `src/findback_backend/vision/evaluation.py`.

| Metric | Definition |
|---|---|
| Per-label AP | All-point interpolated average precision at IoU 0.5. Each prediction is matched, by falling confidence, to the best unused ground-truth box with the same label in the same photo. |
| mAP@0.5 | Mean AP over labels with at least one ground-truth box |
| Precision and recall | Over the detections reported at the app's threshold |
| Category accuracy | Photos whose suggested category equals the labelled one, over photos that have a labelled category |
| Latency | Median and 95th percentile (nearest rank) of the detector's own timing, in ms, on the evaluation machine |

Run it with `--input-size 640` for this model (see `docs/detector_evaluation.md`).

## 5. Evaluation data

**Public:** 70 COCO val2017 photos with 1,093 labelled objects, in [evaluation/detection](../evaluation/detection/README.md) (labels only).

**FindBack's own: none exists** (blocker B2, decision D6). A labelled set of real item photos must be collected with the photographers' consent. Photos must contain no people's faces and no ID or bank cards. Then label it as described in `docs/detector_evaluation.md`.

## 6. Results

### 6a. Compatibility check (2026-12-17), not an evaluation

Ten CC0 or public-domain photos from Wikimedia Commons (two of them paintings), chosen by search term, not labelled and not representative of lost-item photos. They were run through the app's own decoder (`decode_photo`) and detector at input 640 and threshold 0.35 on a Ryzen 7 4800HS CPU. The photos stay outside the repository.

| Photo (search term) | What the detector reported | Suggested category |
|---|---|---|
| Hiker with a backpack | backpack 0.41; one person box (not reported as an object) | Bags |
| Backpack, electrofishing | boat 0.40, backpack 0.37; one person box | Bags |
| Painting "The umbrella" (Krohg) | bird 0.76 and 0.39 (wrong) | none |
| Painted umbrellas ("Les Parapluies de Viborg") | umbrella ×10, 0.71 to 0.48 | Accessories |
| Two foldable phones | cell phone 0.85 and 0.51 (the boxes outline the two phones) | Electronics |
| Leaflet with a phone | nothing | none |
| Handbag, view 1 | suitcase 0.93 | Bags |
| Handbag, view 2 | nothing | none |
| Headphones 1 | toothbrush 0.37 (wrong) | Other (wrong) |
| Headphones 2 | suitcase 0.54 and 0.45 (wrong) | Bags (wrong) |

What this shows: the file is the right format for the decoder (raw grid output, plausible boxes, no `unavailable`), and the detector timed itself at 193 to 352 ms per photo (the slowest was the first run). It also shows that wrong labels are common outside COCO's classes, which is why everything stays a hint. **These ten photos say nothing reliable about accuracy.**

### 6b. Evaluation on labelled FindBack photos (none exist)

| Metric | Value |
|---|---|
| mAP@0.5 | Not measured |
| Precision / recall | Not measured |
| Category accuracy | Not measured |
| Latency median / p95 | Not measured |
| Evaluation set | Not measured (no set exists) |
| Report file and its SHA-256 | Not measured |

### 6c. Evaluation on 70 COCO photos (2026-12-23)

| Setting | Precision | Recall | mAP@0.5 | Median time |
|---|---|---|---|---|
| Before: one look, confidence 0.35, at most 10 | 0.766 | 0.380 | 0.377 | not comparable |
| **Default now: 2 × 2 parts, 0.30, at most 25** | 0.640 | 0.492 | 0.442 | 1.1 s |
| Small server: one look, 0.30, at most 25 | 0.659 | 0.459 | 0.411 | 0.3 s |

Overlap at least 0.5 with the right label, one laptop (Ryzen 7 4800HS). The method, the reports and the limits of this measurement are in `docs/detector_evaluation.md`, section 0.

The parts find 123 more of the 1,093 objects than the old settings and report 175 more wrong or repeated ones. Half of the labelled objects are still missed.

### 6d. Alternatives considered (2026-12-23)

| Alternative | Why not |
|---|---|
| Input 960 instead of parts | Recall 0.503 and mAP 0.438 with one look of 0.8 s: as good on these photos. The file was exported for 640, and parts gain more on large photos in principle (not measured). A possible next step |
| 3 × 3 parts | Ten looks per photo, too slow for a small server |
| YOLOX-M or YOLOX-L | Two to six times the computation of YOLOX-S. The free host has a tenth of a CPU |
| Transformer detectors such as D-FINE | More accurate on COCO according to their authors, Apache 2.0. They need another decoder and probably another runtime; none was downloaded or tried |
| Ultralytics YOLO | AGPL-3.0, excluded by the project's licence rule |
| Another dataset's classes (keys, wallets, glasses) | The real gap for lost items. It needs a model trained on such classes with clear weights and data licences, or an own labelled set. Until then the user draws the box |

## 7. Ethical and privacy considerations

**Data handling**
- Inference runs on the server's CPU only. The image never leaves the machine, and the vision package cannot import network or AI code (`tests/architecture/test_vision_boundaries.py`).
- Originals are never stored. A stored detection comes only from the approved, blurred thumbnail, where the server detects the chosen object again itself. Other objects are not stored.
- A client can never send a detection: no request model accepts one.

**Over-trust**
- A published post outlines only the object its owner chose, without a score.
- The category is changed only when the user presses "Use detected category".
- A detection never approves or publishes a report; moderation and the owner's own review still decide.

## 8. How to update this card

1. Collect and label the evaluation set (B2).
2. Run the tool with `--input-size 640` and keep the JSON report.
3. Copy its numbers into section 6b, together with the model SHA-256, the dataset SHA-256 and the date. Copy them unrounded beyond what the report shows. Do not add numbers from any other source.
4. If the model file changes, repeat the licence review and update section 1.
