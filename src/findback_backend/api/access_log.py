"""Keep query strings out of uvicorn's access log (docs/privacy.md Q6).

uvicorn logs every request line with its query string, which includes the single-use
logout ticket (``/auth/logout/complete?ticket=...``) and Google's ``code`` and ``state``
on the sign-in callback. This filter cuts every text argument of an access-log record at
its first ``?``, so the log keeps the method, path and status but never a query.
"""

import logging
from collections.abc import Mapping
from typing import Final

ACCESS_LOGGER: Final = "uvicorn.access"


def _cut(value: object) -> object:
    return value.split("?", 1)[0] if isinstance(value, str) else value


class QueryStringFilter(logging.Filter):
    """Removes the query string from the arguments of every record it sees."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_cut(arg) for arg in record.args)
        elif isinstance(record.args, Mapping):  # ``logger.info("%(path)s", {...})``
            record.args = {key: _cut(value) for key, value in record.args.items()}
        if isinstance(record.msg, str) and not record.args:
            record.msg = " ".join(word.split("?", 1)[0] for word in record.msg.split(" "))
        return True


def install_access_log_filter(name: str = ACCESS_LOGGER) -> None:
    """Add the filter once to the access logger (idempotent; uvicorn keeps it)."""
    logger = logging.getLogger(name)
    if not any(isinstance(existing, QueryStringFilter) for existing in logger.filters):
        logger.addFilter(QueryStringFilter())
