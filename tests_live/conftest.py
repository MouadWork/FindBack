"""Live suite (Phase 6B-1): real Google endpoints, the Firebase verification project only.

Never part of the normal run. To run it, set in the shell:

* ``FINDBACK_LIVE_6B=1``
* ``FINDBACK_LIVE_ENV_FILE``: the environment file, outside the repository
* ``FINDBACK_LIVE_CONFIRM_PROJECT``: the verification project's ID, typed again

then ``pytest tests_live``. That runs L6 and L7 only. The other checks are skipped until
they are allowed separately, and run only against ``findback-verification``:

* ``FINDBACK_LIVE_ALLOW_READS=1``: L1, two read-only requests
* ``FINDBACK_LIVE_ALLOW_WRITES=1`` and ``FINDBACK_LIVE_LEDGER_DIR``: L2-L5, L8 and L9,
  which create a few users and records and delete them again (``_ledger.py``,
  ``_cleanup.py``)

The gate (``_gate.py``) refuses anything else before a test
is collected; the guards (``_allowlist.py``, ``_guard.py``, ``_firestore_guard.py``) limit
what the tests can reach.

Failures show only the exception type and the line: an assertion message could
otherwise print a token or a secret.
"""

import os
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from tests_live._gate import (
    ALLOW_READS,
    ALLOW_WRITES,
    LiveConfig,
    LiveSuiteRefusedError,
    allow_verification_checks,
    load_live_config,
)
from tests_live._guard import LiveGuards
from tests_live._ledger import LedgerError, pending_ledgers
from tests_live._live_run import LiveRun

HERE = Path(__file__).resolve().parent
LIVE_CONFIG = pytest.StashKey[LiveConfig]()
RUN_REPORT = pytest.StashKey[list[str]]()
_guards = LiveGuards()


def _is_live_run(config: pytest.Config) -> bool:
    return config.inipath is not None and config.inipath.resolve() == HERE / "pytest.ini"


def pytest_configure(config: pytest.Config) -> None:
    if not _is_live_run(config):
        return
    try:
        loaded = load_live_config(os.environ, HERE.parent, proxies=urllib.request.getproxies())
        loaded = allow_verification_checks(loaded, os.environ, HERE.parent)
        if loaded.ledger_dir is not None and pending_ledgers(loaded.ledger_dir):
            raise LiveSuiteRefusedError(
                "live suite refused: an earlier run is not cleaned up; "
                "run python -m tests_live._cleanup first"
            )
    except (LiveSuiteRefusedError, LedgerError) as exc:
        raise pytest.UsageError(str(exc)) from None
    config.stash[LIVE_CONFIG] = loaded
    config.stash[RUN_REPORT] = []
    _guards.install()
    if loaded.reads_allowed or loaded.ledger_dir is not None:
        _guards.use_key_file(loaded.key_file)  # L6 and L7 read the key file themselves


def pytest_unconfigure() -> None:
    _guards.uninstall()


def pytest_ignore_collect(config: pytest.Config) -> bool | None:
    """Under any other configuration (``pytest .``) this folder has no tests."""
    return None if _is_live_run(config) else True


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    call: pytest.CallInfo[None],
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if report.failed and call.excinfo is not None:
        own = [entry for entry in call.excinfo.traceback if Path(entry.path).parent == HERE]
        where = f"{Path(own[-1].path).name}:{own[-1].lineno + 1}" if own else "outside the suite"
        report.longrepr = f"{call.excinfo.typename} at {where} (details withheld)"
        report.sections = []
    return report


@pytest.fixture(scope="session")
def live(pytestconfig: pytest.Config) -> LiveConfig:
    return pytestconfig.stash[LIVE_CONFIG]


@pytest.fixture(scope="session")
def guards() -> LiveGuards:
    return _guards


@pytest.fixture(scope="session")
def reads_allowed(live: LiveConfig) -> None:
    if not live.reads_allowed:
        pytest.skip(f"needs {ALLOW_READS}=1")


@pytest.fixture(scope="module")
def run(live: LiveConfig, pytestconfig: pytest.Config) -> Generator[LiveRun]:
    """One ledger per module. Cleanup runs whether the tests passed or not."""
    if live.ledger_dir is None:
        pytest.skip(f"needs {ALLOW_WRITES}=1")
    if pending_ledgers(live.ledger_dir):
        pytest.fail("an earlier module is not cleaned up")
    current = LiveRun(live, _guards)
    yield current
    problems = current.close()
    report = pytestconfig.stash[RUN_REPORT]
    report.append(f"{current.ledger.path.name}: {'NOT CLEAN' if problems else 'clean'}")
    report += [f"  {problem}" for problem in problems]
    report += [f"  {count} x {call}" for call, count in sorted(current.calls.items())]
    if problems:
        pytest.fail("cleanup is incomplete; run python -m tests_live._cleanup")


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    """IDs and counts only; neither is secret."""
    lines = config.stash.get(RUN_REPORT, [])
    if lines:
        terminalreporter.section("live records")
        for line in lines:
            terminalreporter.write_line(line)
