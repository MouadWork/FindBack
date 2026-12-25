"""The demo container (Codespaces, Docker): no key, no real project, never the public site."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from findback_backend.settings import DEMO_PROJECT_PREFIX, Settings
from scripts.fetch_detector_model import MODEL_INPUT_SIZE, MODEL_SHA256

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = (ROOT / "demo" / "Dockerfile").read_text("utf-8")
START = (ROOT / "demo" / "start.sh").read_text("utf-8")
ORIGIN = (ROOT / "demo" / "origin.conf.template").read_text("utf-8")
DEVCONTAINER = (ROOT / ".devcontainer" / "devcontainer.json").read_text("utf-8")
NGINX = (ROOT / "deploy" / "nginx.conf.template").read_text("utf-8")
PORT = "8600"
# Read by the frontend, not by the backend's settings.
NOT_BACKEND = {"FINDBACK_API_URL", "FINDBACK_API_INTERNAL_URL"}


def devcontainer() -> dict[str, Any]:
    lines = [line for line in DEVCONTAINER.splitlines() if not line.lstrip().startswith("//")]
    data: dict[str, Any] = json.loads("\n".join(lines))
    return data


def test_the_demo_uses_the_emulators_and_no_credential() -> None:
    [project] = re.findall(r"FINDBACK_FIREBASE_PROJECT_ID=(\S+)", START)
    assert project.startswith(DEMO_PROJECT_PREFIX)
    assert f"--project {project} " in START
    assert "FINDBACK_ENV=dev" in START
    for text in (DOCKERFILE, START, DEVCONTAINER):
        assert "GOOGLE_APPLICATION_CREDENTIALS" not in text
        assert not re.search(r"AIza|GEMINI_API_KEY=\S", text)


def test_the_public_image_contains_nothing_of_the_demo() -> None:
    for name in ("Dockerfile", "deploy/start.sh", "deploy/nginx.conf.template", "render.yaml"):
        text = (ROOT / name).read_text("utf-8")
        assert "demo/" not in text, name
        assert "firebase-tools" not in text, name
    copied = re.findall(r"^COPY (?!--from)(.+)", (ROOT / "Dockerfile").read_text("utf-8"), re.M)
    sources = {source for line in copied for source in line.split()[:-1]}
    assert sources == {"pyproject.toml", "uv.lock", "scripts/fetch_detector_model.py"} | {
        "src",
        ".streamlit",
        "deploy",
    }


def test_the_demo_names_only_settings_that_exist() -> None:
    known = {f"FINDBACK_{name.upper()}" for name in Settings.model_fields} | NOT_BACKEND
    for text in (START, DEVCONTAINER):
        named = set(re.findall(r"\bFINDBACK_[A-Z0-9_]*[A-Z0-9]\b", text))
        assert named
        assert named <= known


def test_the_demo_checks_the_same_model_as_the_download_script() -> None:
    assert f"FINDBACK_DETECTOR_MODEL_SHA256={MODEL_SHA256}" in START
    assert f"FINDBACK_DETECTOR_INPUT_SIZE={MODEL_INPUT_SIZE}" in START


def test_every_file_uses_the_same_port() -> None:
    config = devcontainer()
    assert f"PORT={PORT}\n" in START
    assert f"EXPOSE {PORT}\n" in DOCKERFILE
    assert config["forwardPorts"] == [int(PORT)]
    assert list(config["portsAttributes"]) == [PORT]
    assert (ROOT / ".devcontainer" / config["build"]["dockerfile"]).resolve().is_file()


def test_only_nginx_listens_outside_the_container() -> None:
    assert "--host 127.0.0.1 --port 8000" in START
    assert "0.0.0.0" not in START  # noqa: S104 (the address must never appear)
    assert "--no-proxy-headers" in START


def test_the_lines_that_the_start_script_extends_are_in_the_shared_proxy_setup() -> None:
    """``sed`` would silently change nothing if ``deploy/nginx.conf.template`` moved on."""
    assert len(re.findall(r"^http \{", NGINX, re.MULTILINE)) == 1
    assert NGINX.count("proxy_set_header Host $host;") == NGINX.count("proxy_pass ") == 2
    assert "proxy_set_header Origin $visitor_origin;" in START


@pytest.mark.parametrize(
    ("origin", "translated"),
    [
        ("http://localhost:8600", True),
        ("https://localhost", True),
        ("https://localhost.evil.example", False),
        ("https://evil.example", False),
        ("null", False),
    ],
)
def test_only_the_codespaces_proxy_address_is_translated(origin: str, translated: bool) -> None:
    [pattern] = re.findall(r'"~(\S+)" "\$\{PUBLIC_ORIGIN\}"', ORIGIN)
    assert (re.search(pattern, origin) is not None) is translated
