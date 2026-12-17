"""The model setup command, tested without any network access."""

import hashlib
import http.client
import io
import urllib.request
from pathlib import Path
from typing import BinaryIO

import pytest

from findback_backend.settings import Settings
from scripts import fetch_detector_model as fetcher
from tests.backend.unit.vision.test_onnx_yolox import BASE

# Read before any test replaces them.
PINNED = (fetcher.MODEL_BYTES, fetcher.MODEL_SHA256, fetcher.MODEL_INPUT_SIZE)
PAYLOAD = b"not really an onnx model, but the bytes the test publishes"


@pytest.fixture(autouse=True)
def published(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend the published model is ``PAYLOAD`` so nothing large is needed."""
    monkeypatch.setattr(fetcher, "MODEL_BYTES", len(PAYLOAD))
    monkeypatch.setattr(fetcher, "MODEL_SHA256", hashlib.sha256(PAYLOAD).hexdigest())
    monkeypatch.setattr(fetcher, "CHUNK", 8)


def serving(data: bytes, urls: list[str] | None = None) -> fetcher.Opener:
    def opener(url: str) -> BinaryIO:
        if urls is not None:
            urls.append(url)
        return io.BytesIO(data)

    return opener


def refusing(_: str) -> BinaryIO:
    raise AssertionError("no download was expected")


def test_the_model_is_downloaded_verified_and_placed(tmp_path: Path) -> None:
    urls: list[str] = []
    model = fetcher.fetch(tmp_path / "models", opener=serving(PAYLOAD, urls))
    assert model == tmp_path / "models" / fetcher.MODEL_FILE
    assert model.read_bytes() == PAYLOAD
    assert urls == [fetcher.MODEL_URL]
    assert fetcher.MODEL_URL.startswith("https://huggingface.co/opencv/object_detection_yolox/")
    assert sorted(p.name for p in model.parent.iterdir()) == [fetcher.MODEL_FILE]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (PAYLOAD[:-1], "expected"),
        (PAYLOAD + b"!", "larger than the approved model"),
        (PAYLOAD[::-1], "SHA-256 does not match"),
        (b"", "expected"),
    ],
)
def test_a_download_that_does_not_verify_leaves_nothing(
    tmp_path: Path, data: bytes, message: str
) -> None:
    with pytest.raises(fetcher.FetchError, match=message):
        fetcher.fetch(tmp_path, opener=serving(data))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "error", [OSError("connection reset"), TimeoutError(), http.client.IncompleteRead(b"")]
)
def test_a_failed_download_leaves_nothing(tmp_path: Path, error: Exception) -> None:
    def broken(_: str) -> BinaryIO:
        raise error

    with pytest.raises(fetcher.FetchError, match="the download failed"):
        fetcher.fetch(tmp_path, opener=broken)
    assert list(tmp_path.iterdir()) == []


def test_an_installed_model_is_kept_without_downloading(tmp_path: Path) -> None:
    (tmp_path / fetcher.MODEL_FILE).write_bytes(PAYLOAD)
    assert fetcher.fetch(tmp_path, opener=refusing) == tmp_path / fetcher.MODEL_FILE


def test_a_different_file_with_the_same_name_is_never_overwritten(tmp_path: Path) -> None:
    existing = tmp_path / fetcher.MODEL_FILE
    existing.write_bytes(b"someone else's file")
    with pytest.raises(fetcher.FetchError, match="left alone"):
        fetcher.fetch(tmp_path, opener=refusing)
    assert existing.read_bytes() == b"someone else's file"


@pytest.mark.parametrize("inside", ["models", "src/findback_backend/vision", "."])
def test_the_model_is_never_saved_inside_the_repository(inside: str) -> None:
    folder = fetcher.REPOSITORY / inside
    with pytest.raises(fetcher.FetchError, match="outside the repository"):
        fetcher.fetch(folder, opener=refusing)
    assert not (fetcher.REPOSITORY / "models" / fetcher.MODEL_FILE).exists()


def test_redirects_must_stay_on_https() -> None:
    handler = fetcher._HttpsOnlyRedirects()
    request = urllib.request.Request(fetcher.MODEL_URL)  # noqa: S310 (never opened)
    headers = http.client.HTTPMessage()
    with pytest.raises(fetcher.FetchError, match="away from HTTPS"):
        handler.redirect_request(request, io.BytesIO(), 302, "Found", headers, "http://x.test/m")
    moved = handler.redirect_request(
        request, io.BytesIO(), 302, "Found", headers, "https://cdn.test/m"
    )
    assert moved is not None
    assert moved.full_url == "https://cdn.test/m"


def test_the_published_model_is_pinned() -> None:
    assert PINNED == (
        35_858_002,
        "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063",
        640,
    )


def test_the_command_prints_settings_the_app_accepts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], emulator_env: dict[str, str]
) -> None:
    assert emulator_env
    assert fetcher.main([str(tmp_path)], opener=serving(PAYLOAD)) == 0
    out = capsys.readouterr().out
    lines = [line.strip() for line in out.splitlines() if line.strip().startswith("FINDBACK_")]
    assert lines == fetcher.env_lines(tmp_path / fetcher.MODEL_FILE)
    values = dict(line.split("=", 1) for line in lines)
    configured = Settings.model_validate(
        BASE | {key.removeprefix("FINDBACK_").lower(): value for key, value in values.items()}
    )
    assert configured.detector_enabled is True
    assert configured.detector_model_path == tmp_path / fetcher.MODEL_FILE
    assert configured.detector_input_size == fetcher.MODEL_INPUT_SIZE


def test_the_command_reports_a_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert fetcher.main([str(tmp_path)], opener=serving(b"wrong")) == 1
    assert "model not installed" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_the_real_opener_ignores_proxies_and_guards_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[tuple[object, ...]] = []
    opened: list[tuple[str, float]] = []

    class Opener:
        def open(self, url: str, timeout: float) -> BinaryIO:
            opened.append((url, timeout))
            return io.BytesIO(PAYLOAD)

    def build_opener(*handlers: object) -> Opener:
        built.append(handlers)
        return Opener()

    monkeypatch.setattr(urllib.request, "build_opener", build_opener)
    assert fetcher.open_url(fetcher.MODEL_URL).read() == PAYLOAD
    [(proxies, redirects)] = built
    assert isinstance(proxies, urllib.request.ProxyHandler)
    assert not hasattr(proxies, "https_open")  # no proxy route: environment proxies ignored
    assert isinstance(redirects, fetcher._HttpsOnlyRedirects)
    assert opened == [(fetcher.MODEL_URL, fetcher.TIMEOUT_SECONDS)]
