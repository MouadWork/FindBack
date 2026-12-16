"""Object detection architecture rules (architecture section 8.6, amendment Y1, V1).

Detection is local only: the vision package imports no network or AI code, nothing
outside it uses it yet except the dev diagnostics, which only report whether a detector
could run (Phase 11; V3 onwards needs approval and must change this test), clients can
never send a detection, and no model file is part of the repository.
"""

import ast
import importlib
import pkgutil
import sys
import typing
from pathlib import Path

import pytest
from pydantic import BaseModel

import findback_contracts
from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.detections import DetectedObject, DetectionBox, DetectionResult

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"
VISION = SRC / "findback_backend" / "vision"
VISION_FILES = sorted(VISION.rglob("*.py"))
STDLIB = frozenset(sys.stdlib_module_names)

# Third-party and first-party modules the vision package may use. OpenCV and NumPy are
# already installed (Phase 7) and are what the V2 detector will need; nothing else.
ALLOWED_THIRD_PARTY = frozenset({"PIL", "cv2", "numpy"})
ALLOWED_FIRST_PARTY = ("findback_contracts", "findback_backend.vision", "findback_backend.settings")
# Standard-library modules that could reach the network or run other programs.
FORBIDDEN_STDLIB = frozenset(
    {
        "asyncio", "ftplib", "http", "imaplib", "multiprocessing", "poplib", "smtplib",
        "socket", "socketserver", "ssl", "subprocess", "telnetlib", "urllib", "webbrowser",
        "xmlrpc",
    }
)  # fmt: skip
DETECTION_MODELS = (DetectionBox, DetectedObject, DetectionResult)
MODEL_SUFFIXES = frozenset({".onnx", ".pt", ".pth", ".tflite", ".weights", ".safetensors"})
SKIPPED_DIRS = frozenset({".git", ".venv", "node_modules", "__pycache__"})


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
        elif isinstance(node, ast.ImportFrom):
            found.add("<relative>")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name | ast.Attribute):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            if name in {"__import__", "import_module"}:
                found.add("<dynamic>")
    return found


def _name(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def test_the_vision_package_exists() -> None:
    names = {path.name for path in VISION_FILES}
    assert {"base.py", "null.py", "labels.py", "factory.py"} <= names


@pytest.mark.parametrize("path", VISION_FILES, ids=_name)
def test_vision_imports_only_local_image_code(path: Path) -> None:
    for module in _imports(path):
        top = module.split(".")[0]
        if top in STDLIB:
            assert top not in FORBIDDEN_STDLIB, module
            continue
        assert top in ALLOWED_THIRD_PARTY or module.startswith(ALLOWED_FIRST_PARTY), module


def test_the_rule_catches_network_and_ai_imports(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import socket\nimport httpx\nfrom findback_backend.ai import router\n"
        "from . import x\nimportlib.import_module('requests')\n",
        encoding="utf-8",
    )
    found = _imports(probe)
    assert {"socket", "httpx", "findback_backend.ai", "<relative>", "<dynamic>"} <= found
    for module in ("httpx", "findback_backend.ai", "<relative>", "<dynamic>"):
        top = module.split(".")[0]
        assert top not in ALLOWED_THIRD_PARTY
        assert not module.startswith(ALLOWED_FIRST_PARTY)
    assert "socket" in FORBIDDEN_STDLIB


DIAGNOSTICS = SRC / "findback_backend" / "services" / "diagnostics.py"


def test_nothing_uses_detection_yet() -> None:
    """V1 only: no endpoint, photo pipeline, matching, AI or frontend code uses it.

    The one exception is the dev diagnostics service (approved for Phase 11), which
    asks whether the configured detector is a real one and never runs it (next test).
    Connecting detection (V3 Phase 7, V4 Streamlit, V5 M5) needs its own approval and
    must change this test.
    """
    users = {
        _name(path)
        for path in sorted(SRC.rglob("*.py"))
        if not path.is_relative_to(VISION)
        and any(m == "findback_backend.vision" or m.startswith("findback_backend.vision.")
                for m in _imports(path))
    }  # fmt: skip
    assert users == {"findback_backend/services/diagnostics.py"}


def test_diagnostics_only_ask_which_detector_is_configured() -> None:
    """The diagnostics build the detector from the settings and never call it."""
    vision = {m for m in _imports(DIAGNOSTICS) if m.startswith("findback_backend.vision")}
    assert vision == {"findback_backend.vision.factory", "findback_backend.vision.null"}
    source = DIAGNOSTICS.read_text(encoding="utf-8")
    assert ".detect(" not in source
    assert "Image" not in source  # no picture is ever opened


def test_detection_contracts_are_read_only_models() -> None:
    for model in DETECTION_MODELS:
        assert issubclass(model, ReadModel)
        assert not issubclass(model, WriteModel)


def _mentions(annotation: object, targets: tuple[type, ...]) -> bool:
    if annotation in targets:
        return True
    return any(_mentions(arg, targets) for arg in typing.get_args(annotation))


def _all_subclasses(base: type[BaseModel]) -> set[type[BaseModel]]:
    found: set[type[BaseModel]] = set()
    for sub in base.__subclasses__():
        found |= {sub} | _all_subclasses(sub)
    return found


def test_no_request_model_accepts_a_detection() -> None:
    """A client can never send detections: no write model has a field holding one."""
    for info in pkgutil.iter_modules(findback_contracts.__path__, "findback_contracts."):
        importlib.import_module(info.name)
    writers = _all_subclasses(WriteModel)
    assert len(writers) > 10
    for model in writers:
        for name, field in model.model_fields.items():
            assert not _mentions(field.annotation, DETECTION_MODELS), f"{model.__name__}.{name}"


def test_the_mention_check_sees_nested_types() -> None:
    assert _mentions(list[DetectedObject] | None, DETECTION_MODELS)
    assert not _mentions(list[str] | None, DETECTION_MODELS)


def test_no_model_file_is_in_the_repository() -> None:
    """Model download is deferred (Y1-V0): no weights may be added to the project."""
    found: list[str] = []
    stack = [REPO]
    while stack:
        folder = stack.pop()
        for entry in folder.iterdir():
            if entry.is_dir():
                if entry.name not in SKIPPED_DIRS:
                    stack.append(entry)
            elif entry.suffix.lower() in MODEL_SUFFIXES:
                found.append(entry.relative_to(REPO).as_posix())
    assert found == []
