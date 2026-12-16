"""The running environment contains exactly the packages pinned in uv.lock.

Catches packages added, removed or upgraded outside the approved lock. A locked package
counts only if this platform needs it: the lock also lists packages that uv installs
only elsewhere (for example ``httpx2-jsfetch``, for emscripten), so the dependency edges
are followed from the project and their environment markers evaluated here.
"""

import importlib.metadata
import re
import tomllib
from pathlib import Path
from typing import Any

from packaging.markers import Marker

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT_NAME = "findback-python"


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _lock() -> dict[str, Any]:
    with (REPO_ROOT / "uv.lock").open("rb") as handle:
        return tomllib.load(handle)


def _locked() -> dict[str, str]:
    """Every locked package this platform needs, with its version."""
    packages = {_normalized(package["name"]): package for package in _lock()["package"]}
    root = packages[PROJECT_NAME]
    pending: list[dict[str, Any]] = list(root.get("dependencies", []))
    for group in root.get("dev-dependencies", {}).values():
        pending += group
    needed: dict[str, str] = {}
    visited: set[tuple[str, str]] = set()
    while pending:
        edge = pending.pop()
        if "marker" in edge and not Marker(edge["marker"]).evaluate():
            continue
        name = _normalized(edge["name"])
        package = packages[name]
        needed[name] = package["version"]
        for part in ("", *edge.get("extra", [])):
            if (name, part) in visited:
                continue
            visited.add((name, part))
            if part:
                pending += package.get("optional-dependencies", {})[part]
            else:
                pending += package.get("dependencies", [])
    return needed


def _installed() -> dict[str, str]:
    return {
        _normalized(dist.metadata["Name"]): dist.version
        for dist in importlib.metadata.distributions()
    }


def test_installed_packages_match_the_lock_exactly() -> None:
    assert _installed() == _locked()


def test_only_platform_specific_packages_are_left_out() -> None:
    """Whatever the lock holds but this platform skips must be marker-gated elsewhere."""
    every = {_normalized(p["name"]) for p in _lock()["package"]} - {PROJECT_NAME}
    skipped = every - set(_locked())
    gated = {
        _normalized(edge["name"])
        for package in _lock()["package"]
        for edge in package.get("dependencies", [])
        if "marker" in edge and not Marker(edge["marker"]).evaluate()
    }
    assert skipped <= gated


def test_lock_keeps_the_approved_resolution_date() -> None:
    lock = _lock()
    assert lock["options"]["exclude-newer"] == "2026-12-09T21:01:32Z"
    # Phase 8.6, approved 2026-12-15: the only package allowed to be newer.
    assert lock["options"]["exclude-newer-package"] == {"google-genai": "2026-12-10T00:05:00Z"}
