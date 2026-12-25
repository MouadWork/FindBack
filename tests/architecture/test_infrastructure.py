"""Phase 8.8 infrastructure check: the configuration files say what the design says.

Most Phase 8.8 criteria are already covered elsewhere (lock, telemetry, network guard,
routes, boundaries, settings, live-suite opt-ins; see architecture section 11, Phase
8.8). These tests cover the documented facts no other test protected: Streamlit sends
no usage statistics and stays on loopback, the emulators bind to loopback, the local
backend never trusts forwarded headers, secrets and models are ignored by Git, and the
Python version and upload limit agree everywhere they are written down.
"""

import re
import shutil
import subprocess
import tomllib
from json import loads
from pathlib import Path
from typing import Any

import pytest

from findback_contracts.limits import PHOTO_MAX_BYTES

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = "127.0.0.1"
# Each must be ignored: a real file of this kind would hold a secret, a model or a report.
MUST_BE_IGNORED = (
    ".env",
    ".env.local",
    "local.env",
    ".streamlit/secrets.toml",
    "key.pem",
    "my-service-account.json",
    "project-firebase-adminsdk-abc12.json",
    "models/yolox_tiny.onnx",
    ".coverage",
    "htmlcov/index.html",
    "firebase-debug.log",
    "firestore-debug.log",
    ".venv/pyvenv.cfg",
    ".claude/settings.local.json",
)
RISKY_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".onnx", ".pt", ".pth", ".log")


def toml(name: str) -> dict[str, Any]:
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


def git(*args: str) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("git")
    if executable is None:  # pragma: no cover - every checkout used here has Git
        pytest.fail("git is needed to check what the repository tracks")
    return subprocess.run(  # noqa: S603 (fixed arguments, no shell)
        [executable, *args], cwd=ROOT, capture_output=True, text=True, check=False, timeout=60
    )


# --- telemetry and loopback ------------------------------------------------------------------


def test_streamlit_sends_no_usage_statistics() -> None:
    assert toml(".streamlit/config.toml")["browser"]["gatherUsageStats"] is False


def test_streamlit_listens_on_loopback_only_with_xsrf_protection() -> None:
    server = toml(".streamlit/config.toml")["server"]
    assert server["address"] == "localhost"
    assert server["headless"] is True
    assert server["enableXsrfProtection"] is True


def test_the_emulators_bind_to_loopback_without_their_web_ui() -> None:
    emulators = loads((ROOT / "firebase.json").read_text(encoding="utf-8"))["emulators"]
    assert (emulators["auth"]["host"], emulators["auth"]["port"]) == (LOOPBACK, 9099)
    assert (emulators["firestore"]["host"], emulators["firestore"]["port"]) == (LOOPBACK, 8080)
    assert emulators["ui"]["enabled"] is False


def test_the_local_backend_binds_to_loopback_and_ignores_forwarded_headers() -> None:
    script = (ROOT / "scripts" / "run_backend.ps1").read_text(encoding="utf-8")
    assert f"--host {LOOPBACK}" in script
    assert "--no-proxy-headers" in script
    assert "0.0.0.0" not in script  # noqa: S104 (the address must never appear)
    assert "--forwarded-allow-ips" not in script


def test_the_local_backend_turns_local_ai_and_detection_on_only_when_asked() -> None:
    from scripts.fetch_detector_model import MODEL_INPUT_SIZE, MODEL_SHA256

    script = (ROOT / "scripts" / "run_backend.ps1").read_text(encoding="utf-8")
    assert '$env:FINDBACK_OLLAMA_BASE_URL = "http://127.0.0.1:11434"' in script
    assert '$env:FINDBACK_AI_PROVIDERS_ENABLED = "false"' in script  # without the switch
    assert '"FINDBACK_OLLAMA_TEXT_MODEL", "FINDBACK_OLLAMA_VISION_MODEL"' in script  # cleared
    assert "if ($OllamaTextModel -or $OllamaVisionModel) {" in script
    assert "$env:FINDBACK_OLLAMA_TEXT_MODEL = $OllamaTextModel" in script
    assert "$env:FINDBACK_OLLAMA_VISION_MODEL = $OllamaVisionModel" in script
    assert script.count("FINDBACK_OLLAMA_VISION_MODEL = ") == 1  # set by the switch only
    assert f'$env:FINDBACK_DETECTOR_MODEL_SHA256 = "{MODEL_SHA256}"' in script
    assert f'$env:FINDBACK_DETECTOR_INPUT_SIZE = "{MODEL_INPUT_SIZE}"' in script
    assert "OLLAMA_ALLOW_PRIVATE_NETWORK = " not in script


def test_the_local_backend_uses_a_gemini_key_only_when_asked_and_never_shows_it() -> None:
    script = (ROOT / "scripts" / "run_backend.ps1").read_text(encoding="utf-8")
    cleared = script.index('@("FINDBACK_GEMINI_API_KEY", "GEMINI_API_KEY"')
    asked = script.index("if ($Gemini) {")
    assert cleared < asked < script.index("$env:FINDBACK_GEMINI_API_KEY = $key")
    assert script.count("$env:FINDBACK_GEMINI_API_KEY = ") == 1  # set by the switch only
    assert "[switch]$Gemini" in script  # a switch: the key is never a command-line argument
    assert "Read-Host -MaskInput" in script
    shown = [line for line in script.splitlines() if "Write-" in line]
    assert not [line for line in shown if "$key" in line or "$typed " in line or '$typed"' in line]
    assert '.Replace($typed, "[key]")' in script  # Google's message may quote the key
    pattern = script.index("-notmatch '^[A-Za-z0-9_.-]{20,200}$'")
    assert pattern < script.index(
        'Invoke-RestMethod -Uri "https://generativelanguage'
    )  # checked first


def test_the_local_backend_uses_a_real_project_only_with_a_key_file_outside_the_repository() -> (
    None
):
    script = (ROOT / "scripts" / "run_backend.ps1").read_text(encoding="utf-8")
    assert '[string]$FirebaseKeyFile = ""' in script  # off unless the owner names the file
    assert "$emulators = -not $FirebaseKeyFile" in script
    assert script.index('$FirebaseKeyFile.StartsWith("$repo\\"') < script.index("Get-Content")
    assert '$env:FINDBACK_ENV = "preview"' in script
    assert script.count("$env:GOOGLE_APPLICATION_CREDENTIALS = ") == 1
    assert "findback-verif" not in script  # no owner's project or path in the repository
    for variable in ("FIRESTORE_EMULATOR_HOST", "FIREBASE_AUTH_EMULATOR_HOST"):
        assert f'"{variable}", ' in script  # cleared: an inherited one would be refused
    shown = [line for line in script.splitlines() if "Write-" in line]
    assert not [line for line in shown if "$FirebaseWebApiKey" in line or "$account" in line]


# --- secrets and models stay out of Git ------------------------------------------------------


@pytest.mark.parametrize("path", MUST_BE_IGNORED)
def test_sensitive_files_are_ignored_by_git(path: str) -> None:
    assert git("check-ignore", "-q", "--no-index", path).returncode == 0, path


def test_only_the_example_environment_file_is_not_ignored() -> None:
    assert git("check-ignore", "-q", "--no-index", ".env.example").returncode == 1


def test_no_secret_model_or_log_file_is_tracked() -> None:
    tracked = git("ls-files").stdout.splitlines()
    assert tracked
    risky = [
        path
        for path in tracked
        if path.endswith(RISKY_SUFFIXES)
        or "adminsdk" in path
        or "service-account" in path
        or (Path(path).name.startswith(".env") and path != ".env.example")
    ]
    assert risky == []


# --- versions and limits agree ---------------------------------------------------------------


def test_one_python_version_everywhere() -> None:
    project = toml("pyproject.toml")
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert pinned == "3.13"
    assert project["project"]["requires-python"] == ">=3.13,<3.14"
    assert project["tool"]["mypy"]["python_version"] == pinned


def test_streamlit_upload_limit_matches_the_backend_photo_limit() -> None:
    megabytes = toml(".streamlit/config.toml")["server"]["maxUploadSize"]
    assert megabytes * 1024 * 1024 == PHOTO_MAX_BYTES


def test_the_test_run_keeps_its_guards() -> None:
    """Warnings fail tests, markers are strict, and only loopback hosts are reachable."""
    options = toml("pyproject.toml")["tool"]["pytest"]["ini_options"]
    assert options["filterwarnings"][0] == "error"
    assert "--strict-markers" in options["addopts"]
    assert "--allow-hosts=127.0.0.1,::1" in options["addopts"]
    assert options["addopts"][-2:] == ["-m", "not integration"]


# --- continuous integration (owner decision 2026-12-18, B7 option a) ------------------

WORKFLOWS = ROOT / ".github" / "workflows"
PINNED_ACTION = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+(\.\d+)*$")


def workflow_lines() -> list[str]:
    files = sorted(WORKFLOWS.glob("*.yml"))
    assert [path.name for path in files] == ["checks.yml"]
    return files[0].read_text(encoding="utf-8").splitlines()


def test_every_action_is_pinned_to_a_commit_sha() -> None:
    steps = [line.strip() for line in workflow_lines() if line.strip().startswith("- uses:")]
    uses = [step.removeprefix("- uses:").strip() for step in steps]
    assert len(uses) == 3
    assert [use for use in uses if not PINNED_ACTION.fullmatch(use)] == []


def test_ci_runs_the_offline_checks_only_with_read_access() -> None:
    text = "\n".join(workflow_lines())
    assert "permissions:\n  contents: read" in text
    assert "persist-credentials: false" in text
    for command in (
        "uv sync --frozen",
        "ruff check src scripts tests",
        "ruff format --check src scripts tests",
        "uv run --no-sync mypy",
        "--ignore=tests/architecture/test_live_rehearsal.py",
        "uv audit --frozen",
    ):
        assert command in text, command
    assert "-m integration" not in text  # the emulator suite is not run in CI
    assert "secrets." not in text  # no credential of any kind
    assert "python-version-file: .python-version" in text


def test_the_module_behind_the_audit_exception_is_never_used() -> None:
    """GHSA-rr9w-vmjp-9cg9 is in Pillow's ImageMath; the CI audit skips it for that reason."""
    users = [
        path.relative_to(ROOT).as_posix()
        for folder in ("src", "scripts")
        for path in (ROOT / folder).rglob("*.py")
        if "ImageMath" in path.read_text("utf-8")
    ]
    assert users == []
