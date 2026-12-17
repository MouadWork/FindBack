# V0: YOLOX licence and source review

Architecture §8.6, amendment Y1, milestone V0. Researched on 2026-12-17 from the primary sources below, read as text pages only.

**No weights were downloaded.** This review is the "established and reported" step that has to come before any download. The download itself still needs the owner's explicit decision (section 5).

> This is a technical summary of what the sources say. It is not legal advice and makes no legal decision.

## 1. Findings

| Subject | Source | What it says | Assessment |
|---|---|---|---|
| YOLOX code | `LICENSE` in `github.com/Megvii-BaseDetection/YOLOX` (main) | "Apache License, Version 2.0, January 2004". "Copyright (c) 2021-2022 Megvii Inc. All rights reserved." | Permissive and compatible with this project. FindBack does not copy YOLOX code. It reimplements the documented pre- and post-processing (`src/findback_backend/vision/onnx_yolox.py`). |
| YOLOX-Tiny weights | README benchmark table and `demo/ONNXRuntime` README | `yolox_tiny.pth` and `yolox_tiny.onnx` are published as assets of release `0.1.1rc0`, a GitHub **pre-release** of 2021-08-18. | No separate licence or terms for the weights appear in the README, the ONNX README or the release page. The only licence in the repository is Apache-2.0. Whether that licence covers the release assets is **not stated by the authors**. That is an interpretation the owner must accept or reject. |
| ONNX file | GitHub API, release `0.1.1rc0` | Asset `yolox_tiny.onnx`, size **20,219,662 bytes**, created 2021-08-18T12:34:15Z. The `digest` field is `null`. | The authors publish **no checksum**. The SHA-256 must be computed after one download over HTTPS from the URL below and then pinned. |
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
- **To confirm on the real file:** whether this ONNX export holds raw grid outputs (the decoder's assumption) or decodes inside the graph. Any mismatch makes the detector report `unavailable`, never wrong boxes as if valid. The compatibility check in section 4 settles it.

## 3. Licence compatibility conclusion

**Code**
- Compatible (Apache-2.0).

**Weights**
- Compatible **only if** the owner accepts that weights published as assets of an Apache-2.0 repository by its authors are offered under that licence.
- The authors do not say so explicitly, and they publish no checksum.

**Training data**
- COCO annotations are CC BY 4.0: attribute COCO.
- The status of weights trained on Flickr-licensed images is not settled by any source read here.

**Recommendation for the owner's decision**
- Acceptable for a **non-commercial university project**, with attribution to Megvii (YOLOX, Apache-2.0) and to COCO (CC BY 4.0).
- Revisit before any commercial use.
- This is a recommendation, not a legal ruling.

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

Approve or refuse:

> Download `yolox_tiny.onnx` (release 0.1.1rc0, 20,219,662 bytes) once from the URL above, accepting that the weights are used under the repository's Apache-2.0 licence, with attribution to Megvii and COCO, for this non-commercial project.

## Sources

- [YOLOX LICENSE](https://raw.githubusercontent.com/Megvii-BaseDetection/YOLOX/main/LICENSE)
- [YOLOX README](https://github.com/Megvii-BaseDetection/YOLOX)
- [YOLOX ONNXRuntime demo](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime)
- [Release 0.1.1rc0](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0) and its [API entry](https://api.github.com/repos/Megvii-BaseDetection/YOLOX/releases/tags/0.1.1rc0)
- [COCO terms of use (source)](https://raw.githubusercontent.com/cocodataset/cocodataset.github.io/master/dataset/termsofuse.htm)
