"""Download the approved object-detection model once, outside the repository.

This is a manual setup step. The app itself never downloads anything: it only loads a
local file whose SHA-256 is pinned in the settings (architecture section 8.6).

The model is YOLOX-S as published by the OpenCV Zoo (``object_detection_yolox_2022nov``,
640x640 input, COCO's 80 classes). The OpenCV Zoo states that every file in that
directory is licensed under Apache 2.0; the weights come from Megvii's YOLOX release.
See docs/model_card.md before using it.

Usage::

    python scripts/fetch_detector_model.py D:/models

The file is written to ``<folder>/object_detection_yolox_2022nov.onnx`` only after its
size and SHA-256 match the published values. An existing file is never overwritten.
The script prints the settings to put in ``.env``.

Uses only the standard library. Exit codes: 0 the verified model is in place,
1 download or verification failed, 2 bad arguments.
"""

import argparse
import hashlib
import hmac
import http.client
import sys
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO, BinaryIO, Final

MODEL_URL: Final = (
    "https://huggingface.co/opencv/object_detection_yolox/resolve/main/"
    "object_detection_yolox_2022nov.onnx"
)
MODEL_FILE: Final = "object_detection_yolox_2022nov.onnx"
MODEL_BYTES: Final = 35_858_002
MODEL_SHA256: Final = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
MODEL_INPUT_SIZE: Final = 640
TIMEOUT_SECONDS: Final = 60
CHUNK: Final = 1024 * 1024
REPOSITORY: Final = Path(__file__).resolve().parent.parent

Opener = Callable[[str], BinaryIO]


class FetchError(Exception):
    """The model could not be downloaded or did not verify."""


class _HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.startswith("https://"):
            raise FetchError("the download was redirected away from HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(url: str) -> BinaryIO:
    """Open an HTTPS URL, ignoring proxy variables and refusing non-HTTPS redirects."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpsOnlyRedirects())
    response: BinaryIO = opener.open(url, timeout=TIMEOUT_SECONDS)
    return response


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _inside_repository(folder: Path) -> bool:
    return folder.resolve().is_relative_to(REPOSITORY)


def fetch(folder: Path, *, opener: Opener = open_url) -> Path:
    """Download, verify and place the model in ``folder``. Raises ``FetchError``."""
    if _inside_repository(folder):
        raise FetchError("model files must stay outside the repository; choose another folder")
    target = folder / MODEL_FILE
    if target.exists():
        if file_sha256(target) == MODEL_SHA256:
            return target
        raise FetchError(f"{target} exists but is not the approved model; it was left alone")
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / (MODEL_FILE + ".part")
    digest = hashlib.sha256()
    size = 0
    try:
        with opener(MODEL_URL) as response, partial.open("wb") as out:
            while chunk := response.read(CHUNK):
                size += len(chunk)
                if size > MODEL_BYTES:
                    raise FetchError("the download is larger than the approved model")
                digest.update(chunk)
                out.write(chunk)
        if size != MODEL_BYTES:
            raise FetchError(f"the download has {size} bytes, expected {MODEL_BYTES}")
        if not hmac.compare_digest(digest.hexdigest(), MODEL_SHA256):
            raise FetchError("the download's SHA-256 does not match the published value")
        partial.replace(target)
    except (OSError, http.client.HTTPException) as error:
        raise FetchError(f"the download failed ({type(error).__name__})") from error
    finally:
        partial.unlink(missing_ok=True)
    return target


def env_lines(model: Path) -> list[str]:
    return [
        "FINDBACK_DETECTOR_ENABLED=true",
        f"FINDBACK_DETECTOR_MODEL_PATH={model}",
        f"FINDBACK_DETECTOR_MODEL_SHA256={MODEL_SHA256}",
        f"FINDBACK_DETECTOR_INPUT_SIZE={MODEL_INPUT_SIZE}",
    ]


def main(argv: Sequence[str] | None = None, *, opener: Opener = open_url) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="where to keep the model (outside the repo)")
    args = parser.parse_args(argv)
    try:
        model = fetch(args.folder, opener=opener)
    except FetchError as error:
        print(f"model not installed: {error}", file=sys.stderr)
        return 1
    print(f"verified model: {model} ({MODEL_BYTES} bytes, SHA-256 {MODEL_SHA256})")
    print("Add these lines to .env to turn detection on:")
    for line in env_lines(model):
        print(f"  {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
