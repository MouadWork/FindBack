"""The production log configuration in ``deploy/uvicorn-logging.json`` (deployment D-10).

It is loaded here exactly as ``uvicorn --log-config`` loads it, through ``uvicorn.Config``.
"""

import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from findback_backend.api.access_log import ACCESS_LOGGER, install_access_log_filter

LOG_CONFIG = Path(__file__).resolve().parents[3] / "deploy" / "uvicorn-logging.json"
NAMES = ("uvicorn", "uvicorn.error", ACCESS_LOGGER, "findback_backend")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} ", re.MULTILINE)


@pytest.fixture
def restored_logging() -> Iterator[None]:
    """Put every logger this test touches back as it was."""
    saved = {
        name: (lg.handlers[:], lg.filters[:], lg.level, lg.propagate, lg.disabled)
        for name in NAMES
        for lg in [logging.getLogger(name)]
    }
    yield
    for name, (handlers, filters, level, propagate, disabled) in saved.items():
        lg = logging.getLogger(name)
        lg.handlers[:], lg.filters[:] = handlers, filters
        lg.level, lg.propagate, lg.disabled = level, propagate, disabled


def configure() -> None:
    uvicorn.Config("findback_backend.main:create_app", factory=True, log_config=str(LOG_CONFIG))


def test_the_file_is_plain_json_that_writes_only_to_the_console() -> None:
    config = json.loads(LOG_CONFIG.read_text(encoding="utf-8"))
    assert config["disable_existing_loggers"] is False
    streams = {handler["stream"] for handler in config["handlers"].values()}
    assert streams == {"ext://sys.stderr", "ext://sys.stdout"}  # no file: the host keeps logs
    assert {handler["class"] for handler in config["handlers"].values()} == {
        "logging.StreamHandler"
    }


@pytest.mark.usefixtures("restored_logging")
def test_the_apps_own_warnings_get_a_timestamped_handler(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure()
    app_logger = logging.getLogger("findback_backend.vision.onnx_yolox")
    assert app_logger.getEffectiveLevel() == logging.WARNING
    app_logger.info("not shown")
    app_logger.warning("object detection failed (%s)", "ValueError")
    err = capsys.readouterr().err
    assert "not shown" not in err
    assert TIMESTAMP.search(err)
    assert "findback_backend.vision.onnx_yolox: object detection failed (ValueError)" in err


@pytest.mark.usefixtures("restored_logging")
def test_the_access_log_still_drops_query_strings(capsys: pytest.CaptureFixture[str]) -> None:
    configure()
    install_access_log_filter()  # what create_app does after uvicorn applied the config
    logging.getLogger(ACCESS_LOGGER).info(
        '%s - "%s %s HTTP/%s" %d',
        "203.0.113.7:5000",
        "GET",
        "/api/v1/auth/logout/complete?ticket=secret-ticket",
        "1.1",
        303,
    )
    out = capsys.readouterr().out
    assert "/api/v1/auth/logout/complete" in out
    assert "secret-ticket" not in out
    assert "?" not in out
    assert TIMESTAMP.search(out)
