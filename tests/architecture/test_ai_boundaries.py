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


def test_no_real_provider_is_connected_to_the_app() -> None:
    """Real AI calls need their own approval. Connecting one must change this test."""
    assert (SRC / "ai" / "providers" / "ollama.py").is_file()
    assert _users_of("findback_backend.ai.providers.ollama") == set()
    built = {_name(path) for path in FILES if "OllamaProvider(" in path.read_text(encoding="utf-8")}
    assert built <= {"ai/providers/ollama.py"}


def test_there_is_no_cloud_integration() -> None:
    assert not (SRC / "ai" / "providers" / "gemini.py").exists()
    for module in ("google.genai", "google.generativeai", "ollama"):
        assert _users_of(module) == set()
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                bases = {base.id for base in node.bases if isinstance(base, ast.Name)}
                assert "CloudProvider" not in bases, _name(path)


def test_only_the_router_and_the_container_handle_providers() -> None:
    base = "findback_backend.ai.providers.base"
    assert _users_of(f"{base}.CloudProvider") == {"ai/router.py"}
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
