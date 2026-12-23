"""Object detection architecture rules (architecture section 8.6, amendment Y1, V1-V3).

Detection is local only: the vision package imports no network or AI code. Outside it,
only the photo check, the item service (approved thumbnails), the service container
(which builds the one detector), the dev diagnostics and the offline evaluation tool (V6)
use it; matching, AI, the API routers and the frontend do not. Clients can never send a
detection, and no model file is part of the repository.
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


# V3 (Phase 7 integration): exactly these modules use the vision package.
VISION_USERS = frozenset(
    {
        "findback_backend/api/container.py",  # builds the one detector from the settings
        "findback_backend/services/diagnostics.py",  # asks which detector, never runs it
        "findback_backend/services/items.py",  # detects on the approved thumbnail only
        "findback_backend/services/photos.py",  # transient detection in the photo check
        "findback_backend/tools/evaluate_detector.py",  # V6: offline evaluation, never the app
    }
)


def test_only_the_approved_modules_use_detection() -> None:
    """No router, matching, AI, repository or frontend code uses the vision package.

    V4 (Streamlit) shows what the API returns and never imports it; V5 (M5 matching)
    reads the stored ``DetectionResult`` contract in ``ai/tasks/match_rank.py`` and never
    the vision package, so it cannot run a detector.
    """
    users = {
        _name(path)
        for path in sorted(SRC.rglob("*.py"))
        if not path.is_relative_to(VISION)
        and any(m == "findback_backend.vision" or m.startswith("findback_backend.vision.")
                for m in _imports(path))
    }  # fmt: skip
    assert users == VISION_USERS


def test_the_web_app_never_imports_the_offline_tools() -> None:
    """The evaluation tool is run by a developer; no app module may import it."""
    tools = SRC / "findback_backend" / "tools"
    importers = {
        _name(path)
        for path in sorted(SRC.rglob("*.py"))
        if not path.is_relative_to(tools)
        and any(m.startswith("findback_backend.tools") for m in _imports(path))
    }
    assert importers == set()


def test_services_never_build_or_load_a_detector_themselves() -> None:
    """Only the container builds the detector, so a model is verified and loaded once."""
    for name in ("items.py", "photos.py"):
        path = SRC / "findback_backend" / "services" / name
        vision = {m for m in _imports(path) if m.startswith("findback_backend.vision")}
        # ``labels`` is the fixed table of label names and ``chosen`` picks one object out of a
        # finished result; they open no file and no model.
        parts = ("base", "null", "labels", "chosen")
        allowed = {f"findback_backend.vision.{part}" for part in parts}
        assert vision <= allowed, name
        source = path.read_text(encoding="utf-8")
        assert "build_detector" not in source
        assert "load_onnx" not in source
    container = SRC / "findback_backend" / "api" / "container.py"
    assert container.read_text(encoding="utf-8").count("build_detector(settings)") == 1


def test_diagnostics_only_look_at_the_detector_the_app_built() -> None:
    """The diagnostics are given the container's detector and never call it.

    Owner decision D13 (2026-12-18): before, they built a detector from the settings on
    every report, reading, hashing and loading the model file again. Now they cannot
    reach the factory at all, so no report can open, hash or load a model file; the
    checksum check stays in ``build_detector``, called once by the container.
    """
    vision = {m for m in _imports(DIAGNOSTICS) if m.startswith("findback_backend.vision")}
    assert vision == {"findback_backend.vision.base", "findback_backend.vision.null"}
    source = DIAGNOSTICS.read_text(encoding="utf-8")
    assert "build_detector" not in source
    assert "detector_from_file" not in source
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


# The box the user chose or drew: it only says which part of the approved thumbnail the post
# is about. It is stored as the user's choice and never becomes a detection.
USER_CHOSEN_BOX = ("ChosenObject", "box", DetectionBox)


def test_no_request_model_accepts_a_detection() -> None:
    """A client can never send detections: no write model has a field holding one."""
    for info in pkgutil.iter_modules(findback_contracts.__path__, "findback_contracts."):
        importlib.import_module(info.name)
    writers = _all_subclasses(WriteModel)
    assert len(writers) > 10
    for model in writers:
        for name, field in model.model_fields.items():
            if (model.__name__, name, field.annotation) == USER_CHOSEN_BOX:
                continue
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
