"""The production container's files: free plan, no secret inside, only settings that exist."""

import re
from pathlib import Path

import pytest

from findback_backend.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
BLUEPRINT = (ROOT / "render.yaml").read_text("utf-8")
DOCKERFILE = (ROOT / "Dockerfile").read_text("utf-8")
START = (ROOT / "deploy" / "start.sh").read_text("utf-8")
GUIDE = (ROOT / "docs" / "deployment.md").read_text("utf-8")

# Read by deploy/start.sh, the frontend or Google's library, not by the backend's settings.
NOT_BACKEND = {"FINDBACK_PUBLIC_URL", "FINDBACK_API_URL", "FINDBACK_API_INTERNAL_URL"}
SETTINGS = {name.upper() for name in Settings.model_fields} | {
    f"FINDBACK_{name.upper()}" for name in Settings.model_fields
}


def blueprint_entries() -> dict[str, str]:
    """Each variable of the Blueprint with the line that says where its value comes from."""
    return dict(re.findall(r"- key: (\w+)\n\s+(\S.*)", BLUEPRINT))


def test_the_blueprint_uses_the_free_plan_only() -> None:
    assert re.findall(r"^\s*plan: (\S+)", BLUEPRINT, re.MULTILINE) == ["free"]
    assert "disk:" not in BLUEPRINT
    assert "databases:" not in BLUEPRINT


@pytest.mark.parametrize(
    "name",
    ["FINDBACK_FIREBASE_PROJECT_ID", "FINDBACK_FIREBASE_WEB_API_KEY", "FINDBACK_GEMINI_API_KEY"],
)
def test_owner_values_are_asked_for_and_never_stored(name: str) -> None:
    assert blueprint_entries()[name] == "sync: false"


def test_the_signing_key_is_generated_by_the_host() -> None:
    source = blueprint_entries()["FINDBACK_TOKEN_SIGNING_KEY"]
    assert source == "generateValue: true"


def test_the_guide_sets_the_same_values_by_hand_as_the_blueprint() -> None:
    block = re.search(r"```dotenv\n(.*?)```", GUIDE, re.DOTALL)
    assert block is not None
    by_hand = dict(line.strip().split("=", 1) for line in block[1].strip().splitlines())
    blueprint = blueprint_entries()
    assert by_hand.keys() == blueprint.keys() - {"FINDBACK_GEMINI_API_KEY"}  # optional
    fixed = {
        name: source.removeprefix("value: ").strip('"')
        for name, source in blueprint.items()
        if source.startswith("value: ")
    }
    assert fixed
    assert fixed.items() <= by_hand.items()


@pytest.mark.parametrize("text", [BLUEPRINT, DOCKERFILE, START, GUIDE])
def test_only_settings_that_exist_are_named(text: str) -> None:
    named = set(re.findall(r"\bFINDBACK_[A-Z0-9_]*[A-Z0-9]\b", text))
    assert named
    assert named - NOT_BACKEND <= SETTINGS


def test_no_emulator_reaches_production() -> None:
    for text in (BLUEPRINT, DOCKERFILE, START):
        assert "EMULATOR" not in text
    assert "FINDBACK_ENV=prod" in DOCKERFILE


def test_the_api_starts_with_one_worker_and_trusts_no_forwarded_header() -> None:
    assert "--no-proxy-headers --workers 1" in START
    assert "--host 127.0.0.1" in START


def test_the_image_pins_the_model_that_the_script_verifies() -> None:
    pinned = re.search(r"FINDBACK_DETECTOR_MODEL_SHA256=([0-9a-f]{64})", DOCKERFILE)
    assert pinned is not None
    assert pinned[1] in (ROOT / "scripts" / "fetch_detector_model.py").read_text("utf-8")
