"""``POST /photos/check`` and ``POST /photos/redact`` over HTTP (architecture section 8.4).

The real app and the real image pipeline, with drawn pictures and without Firestore:
these routes never need it.
"""

import asyncio
import base64
import io
import json
import logging
import tempfile
import threading
import time
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from httpx2 import Response  # Starlette's TestClient uses httpx2
from PIL import Image

from findback_backend.api.container import ServiceContainer
from findback_backend.api.routers.photos import MAX_IMAGE_JOBS
from findback_backend.domain.actor import Actor
from findback_backend.imaging import export
from findback_backend.main import create_app
from findback_backend.security.photo_tokens import (
    issue_approval_token,
    issue_check_token,
    verify_approval,
)
from findback_backend.security.tokens import TokenSigner
from findback_backend.services import photos as photo_service
from findback_backend.settings import Environment
from findback_contracts.enums import PhotoCheckResult
from findback_contracts.limits import PHOTO_MAX_BYTES, PHOTO_REGIONS_MAX
from findback_contracts.photos import PhotoCheckResponse, PhotoRedactRequest
from tests._factories import settings_for
from tests.fakes.actors import CLIENT_HEADERS, FakeVerifier, auth_headers
from tests.fakes.clock import FakeClock
from tests.fakes.images import encoded, noise, photo

CHECK, REDACT = "/api/v1/photos/check", "/api/v1/photos/redact"
AMINE, SARA = Actor.create("u-amine", "Amine"), Actor.create("u-sara", "Sara")
PREFIX = "data:image/jpeg;base64,"


class Setup:
    def __init__(self) -> None:
        def no_firestore(_settings: object) -> Any:
            raise AssertionError("the photo routes must not need Firestore")

        settings = settings_for(Environment.PROD)
        self.clock = FakeClock()
        self.signer = TokenSigner({"k1": b"p" * 32}, "k1", clock=self.clock)
        self.app = create_app(
            settings,
            verifier=FakeVerifier([AMINE, SARA]),
            services=ServiceContainer(
                settings, client_factory=no_firestore, token_signer=self.signer
            ),
            token_signer=self.signer,
        )
        self.client = TestClient(self.app)

    def check(self, data: bytes, actor: Actor = AMINE) -> Response:
        response: Response = self.client.post(
            CHECK, files={"photo": ("a.jpg", data)}, headers=auth_headers(actor)
        )
        return response

    def redact(
        self,
        data: bytes,
        token: str,
        regions: object = (),
        *,
        actor: Actor = AMINE,
        **changes: Any,
    ) -> Response:
        text = regions if isinstance(regions, str) else json.dumps(regions)
        fields = {"checkToken": token, "regions": text, "reviewed": "true"}
        form = {k: v for k, v in {**fields, **changes}.items() if v is not None}
        response: Response = self.client.post(
            REDACT, files={"photo": ("a.jpg", data)}, data=form, headers=auth_headers(actor)
        )
        return response

    def token(self, data: bytes, result: PhotoCheckResult = PhotoCheckResult.UNAVAILABLE) -> str:
        return issue_check_token(self.signer, AMINE.uid, data, result)


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> Setup:
    """Every test here also proves that no temporary file is ever created."""

    def no_file(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("a photo must never be written to disk")

    monkeypatch.setattr(tempfile, "TemporaryFile", no_file)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", no_file)
    return Setup()


def code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def region(x: int = 20, y: int = 30, width: int = 60, height: int = 50) -> dict[str, int]:
    return {"x": x, "y": y, "width": width, "height": height}


# --- Check ----------------------------------------------------------------------------


def test_check_asks_for_a_manual_review(setup: Setup) -> None:
    response = setup.check(encoded(photo(1280, 960)))
    assert response.status_code == 200
    body = PhotoCheckResponse.model_validate(response.json())
    assert body.result is PhotoCheckResult.UNAVAILABLE
    assert (body.width, body.height) == (640, 480)
    assert "review the photo" in body.advice
    assert (body.source, body.model, body.detected_items) == (None, None, [])
    assert response.headers["cache-control"] == "no-store"


def test_check_returns_suggested_regions_inside_the_image(setup: Setup) -> None:
    card = Image.new("RGB", (1280, 960), (70, 60, 50))
    card.paste((230, 230, 230), (300, 300, 936, 700))
    (found,) = setup.check(encoded(card)).json()["suggestedRegions"]
    assert set(found) == {"x", "y", "width", "height", "kind"}
    assert found["kind"] == "card"
    assert found["x"] <= 150
    assert found["x"] + found["width"] >= 468


@pytest.mark.parametrize("data", [b"", b"plain text", encoded(photo(20, 20), "GIF")])
def test_unusable_files_are_invalid_images(setup: Setup, data: bytes) -> None:
    assert code(setup.check(data)) == (422, "invalid_image")


def test_file_limit_is_ten_megabytes(setup: Setup) -> None:
    padded = encoded(photo(50, 50)) + b"\0" * PHOTO_MAX_BYTES  # bytes after a JPEG are ignored
    assert setup.check(padded[:PHOTO_MAX_BYTES]).status_code == 200  # and stays in memory
    assert code(setup.check(padded[: PHOTO_MAX_BYTES + 1])) == (413, "payload_too_large")


# --- Upload format --------------------------------------------------------------------


def test_sign_in_and_client_header_come_first(setup: Setup) -> None:
    for path in (CHECK, REDACT):
        files = {"photo": ("a.jpg", b"x")}
        assert code(setup.client.post(path, files=files)) == (401, "unauthenticated")
        bare = {k: v for k, v in auth_headers(AMINE).items() if k not in CLIENT_HEADERS}
        response = setup.client.post(path, files=files, headers=bare)
        assert code(response) == (403, "client_header_required")


@pytest.mark.parametrize(
    "request_args",
    [
        {"json": {"photo": "x"}},
        {"data": {"photo": "x"}},
        {"content": b"x"},
        {"content": b"x", "headers": {"content-type": "multipart/form-data"}},
        {"content": b"junk", "headers": {"content-type": "multipart/form-data; boundary=b"}},
        {"files": {"other": ("a.jpg", b"x")}},
        {"files": [("photo", ("a.jpg", b"x")), ("photo", ("b.jpg", b"x"))]},
        {"files": {"photo": ("a.jpg", b"x")}, "data": {"extra": "echo-marker"}},
        {"files": {"photo": (None, b"echo-marker")}},
    ],
)
def test_malformed_uploads_fail_validation(setup: Setup, request_args: dict[str, Any]) -> None:
    headers = {**auth_headers(AMINE), **request_args.pop("headers", {})}
    response = setup.client.post(CHECK, headers=headers, **request_args)
    assert code(response) == (422, "validation_failed")
    assert "echo-marker" not in response.text


# --- Redact ---------------------------------------------------------------------------


def test_check_then_redact_gives_an_approved_clean_thumbnail(setup: Setup) -> None:
    exif = Image.Exif()
    exif[0x010F] = "SecretCamera"
    data = encoded(noise(320, 240), "JPEG", quality=95, exif=exif, comment=b"SecretNote")
    token = setup.check(data).json()["checkToken"]
    response = setup.redact(data, token, [region()])
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"thumbnailDataUrl", "approvalToken"}
    verify_approval(setup.signer, body["approvalToken"], AMINE.uid, body["thumbnailDataUrl"])
    raw = base64.b64decode(body["thumbnailDataUrl"].removeprefix(PREFIX))
    assert b"Secret" not in raw
    with Image.open(io.BytesIO(raw)) as thumbnail:
        assert (thumbnail.format, thumbnail.size) == ("JPEG", (320, 240))
        pixels = np.asarray(thumbnail)
    assert pixels[40:70, 30:70].std(axis=(0, 1)).max() < 8  # blurred
    assert pixels[120:200, 120:200].std(axis=(0, 1)).max() > 30  # untouched


def test_no_region_is_fine_after_a_review(setup: Setup) -> None:
    data = encoded(photo())
    assert setup.redact(data, setup.token(data)).status_code == 200


def test_check_token_attacks_are_refused(setup: Setup) -> None:
    data, other = encoded(photo()), encoded(photo(100, 100))
    good = setup.token(data)
    foreign = TokenSigner({"k1": b"x" * 32}, "k1", clock=setup.clock)
    refused = (
        setup.redact(other, good),  # another photo
        setup.redact(data, good, actor=SARA),  # another user
        setup.redact(data, good[:-2] + ("AA" if good[-2:] != "AA" else "BB")),
        setup.redact(data, "garbage"),
        setup.redact(data, ""),
        setup.redact(data, issue_check_token(foreign, AMINE.uid, data, PhotoCheckResult.OK)),
        setup.redact(
            data, issue_approval_token(setup.signer, AMINE.uid, data, PhotoCheckResult.OK)
        ),
    )
    assert [code(response) for response in refused] == [(422, "photo_check_invalid")] * 7
    setup.clock.advance(15 * 60 * 1000)
    assert code(setup.redact(data, good)) == (422, "photo_check_invalid")


def test_ids_and_cards_are_blocked(setup: Setup) -> None:
    data = encoded(photo())
    token = setup.token(data, PhotoCheckResult.ID_OR_CARD)
    assert code(setup.redact(data, token, [region()])) == (422, "id_or_card_blocked")


@pytest.mark.parametrize(
    "changes",
    [
        {"reviewed": "false"},
        {"reviewed": "yes"},
        {"reviewed": None},
        {"checkToken": None},
        {"regions": "not json"},
        {"regions": ""},
        {"regions": "[" * 30_000},
        {"regions": '"[]"'},
        {"regions": "{}"},
        {"regions": json.dumps([region(x=-1)])},
        {"regions": json.dumps([region(width=0)])},
        {"regions": json.dumps([{**region(), "x": 1.5}])},
        {"regions": json.dumps([{**region(), "x": "1"}])},
        {"regions": json.dumps([{**region(), "x": True}])},
        {"regions": json.dumps([{**region(), "x": 10**30}])},
        {"regions": json.dumps([{**region(), "label": "face"}])},
        {"regions": json.dumps([region(x=320)])},  # outside: never silently ignored
        {"regions": " " * 40_000 + "[]"},
        {"surprise": "x"},
    ],
)
def test_invalid_redact_fields_fail_validation(setup: Setup, changes: dict[str, Any]) -> None:
    data = encoded(photo())
    response = setup.redact(data, setup.token(data), **changes)
    assert code(response) == (422, "validation_failed")


def test_a_field_sent_twice_is_refused(setup: Setup) -> None:
    data = encoded(photo())
    form = {"checkToken": setup.token(data), "reviewed": ["false", "true"]}
    files = {"photo": ("a.jpg", data)}
    response = setup.client.post(REDACT, files=files, data=form, headers=auth_headers(AMINE))
    assert code(response) == (422, "validation_failed")


@pytest.mark.parametrize("missing", ["photo", "regions"])
def test_every_part_is_required(setup: Setup, missing: str) -> None:
    data = encoded(photo())
    parts: dict[str, tuple[str | None, bytes | str]] = {
        "photo": ("a.jpg", data),
        "checkToken": (None, setup.token(data)),
        "regions": (None, "[]"),
        "reviewed": (None, "true"),
    }
    headers = auth_headers(AMINE)
    assert setup.client.post(REDACT, files=parts, headers=headers).status_code == 200
    del parts[missing]
    response = setup.client.post(REDACT, files=parts, headers=headers)
    assert code(response) == (422, "validation_failed")


def test_region_partly_outside_is_blurred_up_to_the_edge(setup: Setup) -> None:
    data = encoded(noise(320, 240), quality=95)
    response = setup.redact(data, setup.token(data), [region(x=260, y=100, width=500)])
    raw = base64.b64decode(response.json()["thumbnailDataUrl"].removeprefix(PREFIX))
    with Image.open(io.BytesIO(raw)) as thumbnail:
        assert np.asarray(thumbnail)[110:140, 270:320].std(axis=(0, 1)).max() < 12


def test_at_most_fifty_regions(setup: Setup) -> None:
    data = encoded(photo())
    token = setup.token(data)
    regions = [region(x=i, y=i, width=5, height=5) for i in range(PHOTO_REGIONS_MAX + 1)]
    assert setup.redact(data, token, regions[:-1]).status_code == 200
    assert code(setup.redact(data, token, regions)) == (422, "validation_failed")


def test_unusable_photo_with_a_valid_token_is_an_invalid_image(setup: Setup) -> None:
    assert code(setup.redact(b"text", setup.token(b"text"))) == (422, "invalid_image")


def test_photo_that_cannot_be_made_small_enough(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(photo_service, "export_jpeg", lambda image: export.export_jpeg(image, 100))
    data = encoded(photo())
    assert code(setup.redact(data, setup.token(data))) == (422, "thumbnail_too_large")


def test_logs_hold_no_token_or_image_data(setup: Setup, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="findback")
    data = encoded(photo())
    token = setup.token(data)
    setup.redact(data, token, actor=SARA)
    setup.redact(data, token, regions="echo-marker")
    setup.check(b"echo-marker")
    assert "photos.redact.check_token" in caplog.text
    assert "echo-marker" not in caplog.text
    assert token not in caplog.text


def test_at_most_two_image_jobs_run_at_once(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    lock = threading.Lock()
    running = 0
    most = 0

    def slow(_image: object) -> list[object]:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return []

    monkeypatch.setattr(photo_service, "suggest_regions", slow)
    data = encoded(photo(50, 50))

    async def send_all() -> list[int]:
        transport = ASGITransport(app=setup.app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            calls = [
                client.post(CHECK, files={"photo": ("a", data)}, headers=auth_headers(AMINE))
                for _ in range(8)
            ]
            return [response.status_code for response in await asyncio.gather(*calls)]

    assert asyncio.run(send_all()) == [200] * 8
    assert most == MAX_IMAGE_JOBS == 2


def test_request_model_also_takes_plain_python_values() -> None:
    """The Streamlit client builds the request from lists, not from JSON text."""
    request = PhotoRedactRequest.model_validate(
        {"check_token": "t", "regions": [region()], "reviewed": True}
    )
    assert request.regions[0].width == 60
