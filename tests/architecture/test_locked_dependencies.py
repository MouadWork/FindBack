"""The running environment contains exactly the packages pinned in uv.lock.

Catches packages added, removed or upgraded outside the approved lock.
"""

import importlib.metadata
import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT_NAME = "findback-python"


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _locked() -> dict[str, str]:
    with (REPO_ROOT / "uv.lock").open("rb") as handle:
        lock = tomllib.load(handle)
    return {
        _normalized(package["name"]): package["version"]
        for package in lock["package"]
        if package["name"] != PROJECT_NAME
    }


def _installed() -> dict[str, str]:
    return {
        _normalized(dist.metadata["Name"]): dist.version
        for dist in importlib.metadata.distributions()
    }


def test_installed_packages_match_the_lock_exactly() -> None:
    assert _installed() == _locked()


def test_lock_keeps_the_approved_resolution_date() -> None:
    with (REPO_ROOT / "uv.lock").open("rb") as handle:
        lock = tomllib.load(handle)
    assert lock["options"]["exclude-newer"] == "2026-12-09T21:01:32Z"
