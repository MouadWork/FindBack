"""AI architecture rules (architecture section 8, Phase 8 decisions)."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "findback_backend"
FILES = sorted(SRC.rglob("*.py"))


def _name(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def _imports(path: Path) -> set[str]:
    """Imported modules, and ``module.name`` for every imported name."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _users_of(prefix: str) -> set[str]:
    return {
        _name(path)
        for path in FILES
        if any(m == prefix or m.startswith(prefix + ".") for m in _imports(path))
    }


OLLAMA = "ai/providers/ollama.py"


def test_ollama_is_connected_through_the_container_only() -> None:
    """Approved 2026-12-17: the container builds Ollama from the settings, nothing else."""
    assert (SRC / OLLAMA).is_file()
    assert _users_of("findback_backend.ai.providers.ollama") == {"api/container.py"}
    built = {_name(path) for path in FILES if "OllamaProvider(" in path.read_text(encoding="utf-8")}
    assert built == {OLLAMA}  # the container uses OllamaProvider.from_settings only
    container = (SRC / "api" / "container.py").read_text(encoding="utf-8")
    assert container.count("OllamaProvider.from_settings(settings)") == 1
    local_classes: set[tuple[str, str]] = set()
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                bases = {base.id for base in node.bases if isinstance(base, ast.Name)}
                if "LocalProvider" in bases:
                    local_classes.add((_name(path), node.name))
    assert local_classes == {(OLLAMA, "OllamaProvider")}


GEMINI = "ai/providers/gemini.py"


def test_gemini_is_the_only_cloud_integration() -> None:
    """Phase 8.6: Gemini is connected through the container only, and nothing else is."""
    assert (SRC / GEMINI).is_file()
    assert _users_of("findback_backend.ai.providers.gemini") == {"api/container.py"}
    built = {_name(path) for path in FILES if "GeminiProvider(" in path.read_text(encoding="utf-8")}
    assert built == {GEMINI}  # the container uses GeminiProvider.from_settings only
    cloud_classes: set[tuple[str, str]] = set()
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                bases = {base.id for base in node.bases if isinstance(base, ast.Name)}
                if "CloudProvider" in bases:
                    cloud_classes.add((_name(path), node.name))
    assert cloud_classes == {(GEMINI, "GeminiProvider")}


def test_the_gemini_sdk_is_loaded_only_by_the_gemini_provider() -> None:
    """No module imports a cloud SDK; only the provider names it, to load it when built."""
    for module in ("google.genai", "google.generativeai", "ollama"):
        assert _users_of(module) == set()
    naming = {
        _name(path)
        for path in FILES
        if "google.genai" in path.read_text(encoding="utf-8")
        or "generativeai" in path.read_text(encoding="utf-8")
    }
    assert naming == {GEMINI}
    ai_files = {_name(path) for path in (SRC / "ai").rglob("*.py")}
    assert _users_of("importlib") & ai_files == {GEMINI}
    assert "httpx" not in _imports(SRC / GEMINI)  # only the Ollama provider may use httpx


def test_only_the_router_and_the_container_handle_providers() -> None:
    base = "findback_backend.ai.providers.base"
    assert _users_of(f"{base}.CloudProvider") == {"ai/router.py", GEMINI}
    assert _users_of("findback_backend.ai.router.AIProviders") == {"api/container.py"}


@pytest.mark.parametrize("path", sorted((SRC / "ai").rglob("*.py")), ids=_name)
def test_ai_code_never_reaches_stored_documents(path: Path) -> None:
    """Secrets, claims and chats cannot be loaded here; tasks only get what they are given."""
    allowed_models = {"findback_backend.domain.models", "findback_backend.domain.models.Item"}
    for module in _imports(path):
        assert not module.startswith(
            ("findback_backend.repositories", "findback_backend.services", "google")
        ), module
        if module.startswith("findback_backend.domain.models"):
            assert module in allowed_models, module


def test_the_simple_match_needs_no_ai_and_no_io() -> None:
    """Section 8.5, B1: deterministic, from public item fields only."""
    files = sorted((SRC / "matching").rglob("*.py"))
    assert [_name(path) for path in files] == ["matching/__init__.py", "matching/simple.py"]
    allowed = {"findback_backend.domain.models", "findback_contracts.enums"}
    allowed |= {"findback_contracts.matches", "collections.abc", "datetime", "re", "typing"}
    for path in files:
        modules = {m for m in _imports(path) if not any(m.startswith(a + ".") for a in allowed)}
        assert modules <= allowed, (_name(path), modules - allowed)
    assert _users_of("findback_backend.matching") == {"services/matches.py"}
