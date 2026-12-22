"""Policies are pure functions (architecture section 7.3).

They may import only the standard library, the shared contracts, the domain model
and each other. No database, web framework, network or clock access.
"""

import ast
import sys
from pathlib import Path

POLICIES = Path(__file__).resolve().parents[2] / "src" / "findback_backend" / "policies"
ALLOWED_PREFIXES = (
    "findback_contracts",
    "findback_backend.domain",
    "findback_backend.policies",
)
FORBIDDEN_STDLIB = frozenset({"time", "datetime", "socket", "os", "random", "secrets", "urllib"})


def _imports(path: Path) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.append(node.module)
    return modules


def _not_allowed(module: str) -> bool:
    top = module.split(".")[0]
    if top in FORBIDDEN_STDLIB:
        return True
    if top in sys.stdlib_module_names:
        return False
    return not any(module == p or module.startswith(p + ".") for p in ALLOWED_PREFIXES)


def test_policy_modules_exist() -> None:
    names = {p.stem for p in POLICIES.glob("*.py")}
    expected = {
        "__init__",
        "decision",
        "items",
        "secrets",
        "claims",
        "chats",
        "messages",
        "reports",
        "notifications",
        "matches",
        "account",
    }
    assert names == expected


def test_policies_import_only_pure_modules() -> None:
    bad = {
        f"{path.name}: {module}"
        for path in POLICIES.glob("*.py")
        for module in _imports(path)
        if _not_allowed(module)
    }
    assert bad == set()


def test_checker_flags_io_and_framework_imports() -> None:
    for module in ("google.cloud.firestore", "fastapi", "httpx", "time", "socket", "os.path"):
        assert _not_allowed(module), module
    for module in ("dataclasses", "enum", "findback_contracts.enums", "findback_backend.domain"):
        assert not _not_allowed(module), module
    assert _not_allowed("findback_backend.repositories")
