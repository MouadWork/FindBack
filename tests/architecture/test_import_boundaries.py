"""Package dependency boundaries (architecture section 3).

The check reads source files with ``ast`` instead of importing them, so it also
covers modules whose dependencies are not installed yet (for example Streamlit).
"""

import ast
import importlib
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
STDLIB = frozenset(sys.stdlib_module_names)
PACKAGES = ("findback_contracts", "findback_backend", "findback_frontend")


@dataclass(frozen=True)
class Boundary:
    """Third-party/first-party modules a package may (allowlist) or must not (denylist) use."""

    allowed: frozenset[str] | None = None
    forbidden: frozenset[str] = frozenset()


BOUNDARIES: dict[str, Boundary] = {
    "findback_contracts": Boundary(allowed=frozenset({"pydantic"})),
    "findback_frontend": Boundary(allowed=frozenset({"streamlit", "httpx", "findback_contracts"})),
    "findback_backend": Boundary(forbidden=frozenset({"streamlit", "findback_frontend"})),
}


def imported_modules(source: str) -> set[str]:
    """Top-level names of every absolute import, including literal dynamic imports."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            is_dynamic = (
                isinstance(func, ast.Name) and func.id in {"__import__", "import_module"}
            ) or (isinstance(func, ast.Attribute) and func.attr == "import_module")
            first = node.args[0]
            if is_dynamic and isinstance(first, ast.Constant) and isinstance(first.value, str):
                found.add(first.value.split(".")[0])
    return found


def violations(
    package: str, boundary: Boundary, files: list[Path], root: Path = REPO_ROOT
) -> list[str]:
    problems: list[str] = []
    for path in files:
        shown = path.relative_to(root).as_posix()
        for module in sorted(imported_modules(path.read_text(encoding="utf-8"))):
            if module in STDLIB or module == package:
                continue
            not_allowed = boundary.allowed is not None and module not in boundary.allowed
            if not_allowed or module in boundary.forbidden:
                problems.append(f"{shown} imports {module}")
    return problems


def package_files(package: str) -> list[Path]:
    return sorted((SRC / package).rglob("*.py"))


@pytest.mark.parametrize("package", PACKAGES)
def test_package_exists_and_imports(package: str) -> None:
    assert package_files(package), f"{package} has no modules"
    assert importlib.import_module(package).__name__ == package


@pytest.mark.parametrize("package", sorted(BOUNDARIES))
def test_package_respects_its_boundary(package: str) -> None:
    assert violations(package, BOUNDARIES[package], package_files(package)) == []


def test_every_package_has_a_boundary_rule() -> None:
    assert set(BOUNDARIES) == set(PACKAGES)
    on_disk = {p.name for p in SRC.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))}
    assert on_disk == set(PACKAGES)


def test_scripts_use_only_the_standard_library() -> None:
    scripts = sorted((REPO_ROOT / "scripts").rglob("*.py"))
    assert scripts
    assert violations("scripts", Boundary(allowed=frozenset()), scripts) == []


# --- The checker itself --------------------------------------------------------------


def test_checker_finds_plain_and_from_imports() -> None:
    source = "import streamlit as st\nfrom firebase_admin import auth\nimport os.path\n"
    assert imported_modules(source) == {"streamlit", "firebase_admin", "os"}


def test_checker_finds_literal_dynamic_imports() -> None:
    source = "import importlib\nimportlib.import_module('google.genai')\n__import__('ollama')\n"
    assert {"google", "ollama"} <= imported_modules(source)


def test_checker_ignores_relative_imports() -> None:
    assert imported_modules("from . import sibling\nfrom ..pkg import x\n") == set()


def test_checker_reports_allowlist_violations(tmp_path: Path) -> None:
    probe = tmp_path / "page.py"
    probe.write_text(
        "import firebase_admin\nimport httpx\nimport json\nfrom findback_frontend import x\n",
        encoding="utf-8",
    )
    found = violations("findback_frontend", BOUNDARIES["findback_frontend"], [probe], tmp_path)
    assert found == ["page.py imports firebase_admin"]


def test_checker_reports_denylist_violations(tmp_path: Path) -> None:
    probe = tmp_path / "service.py"
    probe.write_text("import streamlit\nimport fastapi\n", encoding="utf-8")
    found = violations("findback_backend", BOUNDARIES["findback_backend"], [probe], tmp_path)
    assert found == ["service.py imports streamlit"]


# Narrow adapters: the Auth SDK and outgoing HTTP stay in the auth package (Phase 6), with
# one approved exception, the local AI provider (Phase 8, decision 10).
ADAPTERS: dict[str, frozenset[str]] = {
    "firebase_admin": frozenset({"auth/sessions.py"}),
    "httpx": frozenset(
        {"auth/firebase_identity.py", "auth/google_oauth.py", "ai/providers/ollama.py"}
    ),
}


def backend_files_importing(module: str) -> set[str]:
    root = SRC / "findback_backend"
    return {
        path.relative_to(root).as_posix()
        for path in package_files("findback_backend")
        if module in imported_modules(path.read_text(encoding="utf-8"))
    }


@pytest.mark.parametrize("module", sorted(ADAPTERS))
def test_sdk_is_used_only_by_its_adapter(module: str) -> None:
    assert backend_files_importing(module) == ADAPTERS[module]
