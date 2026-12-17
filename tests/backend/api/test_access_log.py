"""No query string reaches uvicorn's access log (docs/privacy.md Q6)."""

import logging
from collections.abc import Iterator

import pytest

from findback_backend.api.access_log import (
    ACCESS_LOGGER,
    QueryStringFilter,
    install_access_log_filter,
)
from findback_backend.main import create_app
from findback_backend.settings import Environment
from tests._factories import settings_for

# The format and arguments uvicorn 0.56 uses for an access-log line.
UVICORN_FORMAT = '%s - "%s %s HTTP/%s" %d'
TICKET = "/api/v1/auth/logout/complete?ticket=secret-ticket-value"
CALLBACK = "/api/v1/auth/google/callback?code=oauth-code&state=oauth-state"


@pytest.fixture
def access_logger() -> Iterator[logging.Logger]:
    logger = logging.getLogger(ACCESS_LOGGER)
    saved = list(logger.filters)
    yield logger
    logger.filters[:] = saved


def test_the_app_installs_the_filter_and_query_strings_are_dropped(
    access_logger: logging.Logger, caplog: pytest.LogCaptureFixture
) -> None:
    access_logger.filters.clear()
    create_app(settings_for(Environment.PROD))
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        for path in (TICKET, CALLBACK, "/api/v1/items/abc"):
            access_logger.info(UVICORN_FORMAT, "127.0.0.1:5000", "GET", path, "1.1", 303)
    lines = [record.getMessage() for record in caplog.records]
    assert lines == [
        '127.0.0.1:5000 - "GET /api/v1/auth/logout/complete HTTP/1.1" 303',
        '127.0.0.1:5000 - "GET /api/v1/auth/google/callback HTTP/1.1" 303',
        '127.0.0.1:5000 - "GET /api/v1/items/abc HTTP/1.1" 303',
    ]
    for secret in ("secret-ticket-value", "oauth-code", "oauth-state"):
        assert secret not in caplog.text


def test_installing_twice_adds_one_filter(access_logger: logging.Logger) -> None:
    access_logger.filters.clear()
    install_access_log_filter()
    install_access_log_filter()
    assert sum(isinstance(f, QueryStringFilter) for f in access_logger.filters) == 1


def test_a_preformatted_message_is_cleaned_too() -> None:
    record = logging.LogRecord(ACCESS_LOGGER, logging.INFO, "x", 1, f"GET {TICKET} 303", (), None)
    assert QueryStringFilter().filter(record)
    assert record.getMessage() == "GET /api/v1/auth/logout/complete 303"


def test_non_text_arguments_are_kept() -> None:
    record = logging.LogRecord(ACCESS_LOGGER, logging.INFO, "x", 1, "%s %d", ("/a?b", 200), None)
    QueryStringFilter().filter(record)
    assert record.args == ("/a", 200)


def test_named_arguments_are_cleaned_too() -> None:
    record = logging.LogRecord(
        ACCESS_LOGGER,
        logging.INFO,
        "x",
        1,
        "%(path)s %(status)d",
        ({"path": TICKET, "status": 303},),
        None,
    )
    assert isinstance(record.args, dict)  # logging unwraps a single mapping argument
    QueryStringFilter().filter(record)
    assert record.getMessage() == "/api/v1/auth/logout/complete 303"
