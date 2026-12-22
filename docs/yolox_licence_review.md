# V0: YOLOX licence and source review

Architecture §8.6, amendment Y1, milestone V0. Researched on 2026-12-17 from the primary sources below, read as text pages only.

**Outcome (2026-12-17):** the owner chose a fifth option, E: the OpenCV Zoo export of YOLOX-S, whose publisher states Apache 2.0 for the file (section 6). The official YOLOX-Tiny file below was **not** downloaded. Sections 1 to 5 are kept as the record of why.

> This is a technical summary of what the sources say. It is not legal advice and makes no legal decision.

## 1. Findings

| Subject | Source | What it says | Assessment |
|---|---|---|---|
| YOLOX code | `LICENSE` in `github.com/Megvii-BaseDetection/YOLOX` (main) | "Apache License, Version 2.0, January 2004". "Copyright (c) 2021-2022 Megvii Inc. All rights reserved." | Permissive and compatible with this project. FindBack does not copy YOLOX code. It reimplements the documented pre- and post-processing (`src/findback_backend/vision/onnx_yolox.py`). |
| YOLOX-Tiny weights | README benchmark table and `demo/ONNXRuntime` README | `yolox_tiny.pth` and `yolox_tiny.onnx` are published as assets of release `0.1.1rc0`, a GitHub **pre-release** of 2021-08-18. | No separate licence or terms for the weights appear in the README, the ONNX README or the release page. The only licence in the repository is Apache-2.0. Whether that licence covers the release assets is **not stated by the authors**. That is an interpretation the owner must accept or reject. |
| ONNX file | GitHub API, release `0.1.1rc0` | Asset `yolox_tiny.onnx`, size **20,219,662 bytes**, created 2021-08-18T12:34:15Z. The `digest` field is `null`. | The authors publish **no checksum**. The SHA-256 must be computed after one download over HTTPS from the URL below and then pinned. |
| Weights licence, upstream discussion (checked 2026-12-17) | Issues [#1865](https://github.com/Megvii-BaseDetection/YOLOX/issues/1865) (opened 2026-03-31) and [#1915](https://github.com/Megvii-BaseDetection/YOLOX/issues/1915) (opened 2026-11-02) | Both ask whether the official 0.1.1rc0 checkpoints are covered by Apache-2.0. Both are open, with 4 comments each, all of them further questions. **No maintainer has answered.** | The weights' licence is **explicitly unresolved upstream**. It must not be assumed to follow the code licence. |
| Training data: COCO annotations | `cocodataset.org` terms (`dataset/termsofuse.htm` in `cocodataset/cocodataset.github.io`) | "licensed under a Creative Commons Attribution 4.0 License" | CC BY 4.0 requires attribution. The model card should credit COCO. |
| Training data: COCO images | same page | "The COCO Consortium does not own the copyright of the images. Use of the images must abide by the Flickr Terms of Use. The users of the images accept full responsibility for the use of the dataset…" | FindBack never downloads or distributes COCO images. Whether weights trained on them carry any obligation is an **open legal question** that the sources do not answer. |
| Excluded alternatives | Architecture §8.6 | AGPL and GPL models, for example Ultralytics, are excluded. | Unchanged. |

## 2. The exact file that would be used

- **URL:** `https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.onnx`
- **Expected size:** 20,219,662 bytes (GitHub API). A downloaded file of a different size must be rejected.
- **Variant:** YOLOX-Tiny, 416 × 416 input, 5.06 M parameters, 6.45 GFLOPs.
- **Reported accuracy:** 32.8 mAP on COCO val2017. This is the authors' figure, not a FindBack measurement.

**Compatibility with the FindBack decoder** (`src/findback_backend/vision/onnx_yolox.py`):
- **Input size:** 416 matches `YOLOX_TINY_INPUT`.
- **Grid rows:** strides 8/16/32 give 3,549 rows, the shape the decoder expects.
- **Normalisation:** the 0.1.1rc0 release notes say the mean/std normalisation was removed ("This will make the old weights incompatible"). That matches the decoder's raw BGR 0–255 input. Use only 0.1.1rc0 weights, never the "legacy" `yolox_tiny_32dot8.pth`.
- **To confirm on the real file:** whether this ONNX export holds raw grid outputs (the decoder's assumption) or decodes inside the graph. A wrong output shape or non-finite values give `unavailable`. An in-graph decode keeps the same shape, so the decoder also rejects any candidate whose centre is more than 8 cells from its own grid cell (pixel coordinates, not offsets) and reports `unavailable` instead of misplaced boxes. This guard is tested only on synthetic outputs. The compatibility check in section 4 settles it on the real file.

## 3. Licence compatibility conclusion

**Code**
- Compatible (Apache-2.0).

**Weights**
- **Unresolved.** The authors state no licence for the weights and publish no checksum.
- Users have asked publicly since March 2026, and no maintainer has answered.
- Treating the weights as Apache-2.0 is an assumption, not a finding.

**Training data**
- COCO annotations are CC BY 4.0: attribute COCO.
- The status of weights trained on Flickr-licensed images is not settled by any source read here.

**Options for the owner** (a recommendation, not a legal ruling)

| Option | What it means | Risk |
|---|---|---|
| A. Keep detection off | Ship with `NullDetector`. Every detection feature already degrades to "unavailable", and the app is complete without it. | None. The cost is no object hints. |
| B. Use the official weights for local, non-commercial evaluation only | Download once, keep the file outside the repository and never redistribute it. Attribute Megvii and COCO. Detection stays off in any deployment until the licence is clarified. | Low: private use of a publicly offered file, but the licence is unconfirmed. |
| C. Use the official weights in a deployment | As B, but with detection switched on for users. | The licence for that use is unconfirmed. The uncertainty is greater for anything beyond a course project. |
| D. Train our own weights with the Apache-2.0 code | Needs a dataset with clear terms, GPU time and a new evaluation. | It is a large piece of work, and COCO itself carries the image-terms question. |

**Recommendation:** A for the release, and B if the owner wants real measurements for the model card. Ask the maintainers, for example in issue #1915, before choosing C.

## 4. What happens after approval (V0 checklist)

1. Download the one file above, once, into a folder **outside** the repository (for example `D:\dev-tmp\findback-python\models\`). `tests/architecture/test_vision_boundaries.py::test_no_model_file_is_in_the_repository` keeps model files out of the repository.
2. Check that the size is 20,219,662 bytes, compute the SHA-256, and record it in `docs/model_card.md` and in this file.
3. Configure the model locally only (never committed):
   - `FINDBACK_DETECTOR_ENABLED=true`
   - `FINDBACK_DETECTOR_MODEL_PATH=<file>`
   - `FINDBACK_DETECTOR_MODEL_SHA256=<hash>`
4. Run the compatibility check: load the model with the factory and run it on a few photos taken for the purpose. It must return `ok` results with plausible boxes. If the outputs are already decoded, adapt `onnx_yolox.py`, with tests, before enabling the model.
5. Only then: the opt-in `ml/` tests and the V6 evaluation on labelled photos (B2).

## 5. Decision needed from the owner (B1)

Choose an option from section 3. For option B, the approval would read:

> Download `yolox_tiny.onnx` (release 0.1.1rc0, 20,219,662 bytes) once from the URL above, keep it outside the repository and never redistribute it, and use it only locally to evaluate the detector. Detection stays off in any deployment until the weights' licence is clarified.

## 6. Decision: option E, the OpenCV Zoo YOLOX-S export (2026-12-17)

Researched from the publisher's pages on 2026-12-17, then chosen by the owner.

| Subject | Source | What it says |
|---|---|---|
| File | `huggingface.co/opencv/object_detection_yolox` (the OpenCV Zoo) | `object_detection_yolox_2022nov.onnx`, 35,858,002 bytes, published SHA-256 `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063`. YOLOX-S, 640 × 640 input. |
| Licence statement | The same model card | "All files in this directory are licensed under Apache 2.0 License." The `LICENSE` file is the Apache License 2.0, "Copyright (c) 2021-2022 Megvii Inc." |
| Origin | The same model card | Contributed by Sri Siddarth Chakaravarthy (GSoC 2022, OpenCV); weights credited to the Megvii YOLOX repository. |
| Publisher's accuracy | The same model card | AP 0.405, AP50 0.593 on COCO val2017 (their figure). |

**Why this is clearer than option B.** Unlike the official 0.1.1rc0 release, this file comes with an explicit licence statement from its publisher and a published checksum.

**What remains open.** The OpenCV Zoo's statement is the only licence statement for these weights. Megvii itself has still not stated a weights licence (issues #1865 and #1915), and the COCO image-terms question in section 1 is unchanged. FindBack relies on the publisher's statement; this is a summary of the sources, not legal advice.

**What was done**
1. Downloaded once over HTTPS to `D:\dev-tmp\findback-python\models\`, outside the repository. Size and SHA-256 match the published values.
2. Compatibility check: the file has raw grid outputs, 8,400 rows at 640 × 640, so the existing decoder works without changes. `FINDBACK_DETECTOR_INPUT_SIZE` (default 416) now selects 640. Results are in `docs/model_card.md`, section 6a.
3. `scripts/fetch_detector_model.py` repeats step 1 on another machine and verifies the file. The app never downloads it.
4. Detection stays off by default. It is turned on only by setting the variables locally.

## Sources

- [YOLOX LICENSE](https://raw.githubusercontent.com/Megvii-BaseDetection/YOLOX/main/LICENSE)
- [YOLOX README](https://github.com/Megvii-BaseDetection/YOLOX)
- [YOLOX ONNXRuntime demo](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime)
- [Release 0.1.1rc0](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0) and its [API entry](https://api.github.com/repos/Megvii-BaseDetection/YOLOX/releases/tags/0.1.1rc0)
- [OpenCV Zoo YOLOX model card](https://huggingface.co/opencv/object_detection_yolox)
- [COCO terms of use (source)](https://raw.githubusercontent.com/cocodataset/cocodataset.github.io/master/dataset/termsofuse.htm)
