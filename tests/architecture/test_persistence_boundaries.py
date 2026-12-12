"""Layering of the persistence code (architecture section 7.3).

* Repositories store and load documents only: no services, policies or web framework.
* Services never import the web framework.
* Every service method that writes through ``run_transaction`` also calls a policy,
  so no write can skip authorization.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "findback_backend"
REPOSITORIES = SRC / "repositories"
SERVICES = SRC / "services"
WRITING_SERVICES = ("items", "claims", "chats", "reports")


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def _starts(module: str, prefixes: tuple[str, ...]) -> bool:
    return any(module == p or module.startswith(p + ".") for p in prefixes)


@pytest.mark.parametrize("path", sorted(REPOSITORIES.glob("*.py")), ids=lambda p: p.name)
def test_repositories_import_no_services_policies_or_web(path: Path) -> None:
    forbidden = (
        "findback_backend.services",
        "findback_backend.policies",
        "findback_backend.api",
        "fastapi",
        "starlette",
    )
    assert sorted(m for m in _imports(path) if _starts(m, forbidden)) == []


@pytest.mark.parametrize("path", sorted(SERVICES.glob("*.py")), ids=lambda p: p.name)
def test_services_import_no_web_framework(path: Path) -> None:
    forbidden = ("findback_backend.api", "fastapi", "starlette")
    assert sorted(m for m in _imports(path) if _starts(m, forbidden)) == []


def _calls(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            func = sub.func
            if isinstance(func, ast.Name):
                names.add(func.id)
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
    return names


def _policy_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module
        and node.module.startswith("findback_backend.policies.")
        for alias in node.names
        if alias.name.startswith(("can_", "item_return_step"))
    }


@pytest.mark.parametrize("name", WRITING_SERVICES)
def test_every_transactional_method_calls_a_policy(name: str) -> None:
    path = SERVICES / f"{name}.py"
    policies = _policy_names(path)
    assert policies, f"{name} imports no policy"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    methods = [
        node
        for cls in tree.body
        if isinstance(cls, ast.ClassDef)
        for node in cls.body
        if isinstance(node, ast.FunctionDef)
    ]
    writers = [m for m in methods if "run_transaction" in _calls(m)]
    assert writers, f"{name} has no transactional method"
    for method in writers:
        assert _calls(method) & policies, f"{name}.{method.name} writes without a policy"
