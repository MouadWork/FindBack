"""The vision-model evaluation tool (offline, with a fake local model) and its helper."""

import hashlib
import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest

from findback_backend.ai.providers.ollama import OllamaProvider
from findback_backend.ai.sensitivity import AIRequest, ImagePart
from findback_backend.tools import _local_ai, evaluate_vision
from findback_backend.tools.evaluate_vision import ManifestError, parse_manifest
from findback_contracts.enums import ItemCategory
from tests.fakes.ai import DOWN, FakeLocal
from tests.fakes.images import encoded, photo

REPO = Path(__file__).resolve().parents[4]
PHOTOS = {"bag.jpg": encoded(photo(320, 240)), "face.jpg": encoded(photo(300, 200))}


def entry(file: str, **fields: Any) -> dict[str, Any]:
    base = {
        "file": file,
        "sha256": hashlib.sha256(PHOTOS.get(file, b"")).hexdigest(),
        "categories": ["bags"],
        "personVisible": False,
        "faceVisible": False,
    }
    return {**base, **fields}


def manifest(*photos: dict[str, Any]) -> str:
    face = entry("face.jpg", categories=["clothing"], personVisible=True, faceVisible=True)
    chosen = photos or (entry("bag.jpg"), face)
    return json.dumps({"name": "tiny", "version": 1, "photos": list(chosen)})


def test_a_manifest_is_parsed() -> None:
    bag, face = parse_manifest(manifest())
    assert (bag.file, bag.categories, bag.person, bag.face) == (
        "bag.jpg",
        frozenset({ItemCategory.BAGS}),
        False,
        False,
    )
    assert (face.person, face.face) == (True, True)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("nope", "not JSON"),
        ('{"photos": []}', "non-empty list"),
        (manifest(entry("bag.jpg"), entry("bag.jpg")), "repeat"),
        (manifest("bag.jpg"), "JSON object"),  # type: ignore[arg-type]
        (manifest(entry("../bag.jpg")), "plain file name"),
        (manifest(entry("")), "plain file name"),
        (manifest(entry("bag.jpg", sha256="abc")), "64 hexadecimal"),
        (manifest(entry("bag.jpg", categories=[])), "non-empty list"),
        (manifest(entry("bag.jpg", categories=["shoes"])), "unknown category"),
        (manifest(entry("bag.jpg", personVisible="yes")), "true or false"),
        (manifest(entry("bag.jpg", faceVisible=True)), "needs a visible person"),
    ],
)
def test_bad_manifests_are_refused(text: str, message: str) -> None:
    with pytest.raises(ManifestError, match=message):
        parse_manifest(text)


def test_the_committed_manifest_is_valid() -> None:
    photos = parse_manifest((REPO / "evaluation" / "vision" / "cc0-photos.json").read_text("utf-8"))
    assert len(photos) == 10
    assert sum(p.person for p in photos) == 3
    assert sum(p.face for p in photos) == 1


@pytest.fixture
def workspace(tmp_path: Path) -> dict[str, Path]:
    folder = tmp_path / "photos"
    folder.mkdir()
    for name, data in PHOTOS.items():
        (folder / name).write_bytes(data)
    path = tmp_path / "manifest.json"
    path.write_text(manifest(), encoding="utf-8")
    return {"manifest": path, "photos": folder, "out": tmp_path / "report.json"}


def argv(workspace: dict[str, Path], *extra: str) -> list[str]:
    paths = [str(workspace["manifest"]), "--photos", str(workspace["photos"])]
    return [*paths, "--ollama-model", "vision-m", "--out", str(workspace["out"]), *extra]


SAFE = {"hasSensitiveData": False, "isIdOrBankCard": False, "detectedItems": [], "advice": "ok"}
BAG = {"title": "Bag", "category": "bags", "color": "brown", "description": "A bag."}


def judge(request: AIRequest) -> str:
    """Flags the second photo only; describes every photo as a bag."""
    (image,) = request.parts
    assert isinstance(image, ImagePart)
    assert image.jpeg.startswith(b"\xff\xd8")
    if request.task == "sensitive_check":
        wide = image.jpeg == encoded_like(PHOTOS["face.jpg"])
        return json.dumps({**SAFE, "hasSensitiveData": wide, "detectedItems": ["face"] * wide})
    return json.dumps(BAG)


def encoded_like(data: bytes) -> bytes:
    from findback_backend.imaging.decode import decode_photo
    from findback_backend.imaging.export import export_jpeg
    from findback_backend.services.photos import AI_IMAGE_MAX_BYTES

    return export_jpeg(decode_photo(data), AI_IMAGE_MAX_BYTES)


def test_the_tool_reports_what_it_measured(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    local = FakeLocal(judge)
    assert evaluate_vision.main(argv(workspace), local=local) == 0
    report = json.loads(workspace["out"].read_text("utf-8"))
    check, describe = report["results"]["check"], report["results"]["describe"]
    assert (check["answered"], check["failures"]) == (2, 0)
    assert (check["faceRecall"], check["personRecall"], check["falseAlarms"]) == (1.0, 1.0, 0.0)
    assert check["idOrCardClaims"] == 0
    assert (describe["answered"], describe["categoryAccuracy"]) == (2, 0.5)  # face.jpg: bags
    assert (describe["personTextWithheld"], describe["mentionsPeople"]) == (0, 0)
    assert report["perPhoto"][1]["check"] == {
        "sensitive": True,
        "idOrCard": False,
        "items": ["face"],
    }
    assert report["perPhoto"][0]["describe"]["category"] == "bags"
    assert report["model"] == "vision-m"
    digest = hashlib.sha256(workspace["manifest"].read_bytes()).hexdigest()
    assert report["manifest"] == {"file": "manifest.json", "sha256": digest}
    assert [r.task for r in local.requests] == ["sensitive_check", "describe_photo"] * 2
    printed = capsys.readouterr().out
    assert "face recall 1.0" in printed
    assert "category accuracy 0.5" in printed
    assert "person text withheld 0 mentions people 0" in printed


def test_failed_answers_are_counted_not_guessed(workspace: dict[str, Path]) -> None:
    assert evaluate_vision.main(argv(workspace), local=FakeLocal(DOWN)) == 0
    report = json.loads(workspace["out"].read_text("utf-8"))
    results = report["results"]
    assert (results["check"]["failures"], results["describe"]["failures"]) == (2, 2)
    assert results["check"]["faceRecall"] is None
    assert results["describe"]["categoryAccuracy"] is None
    assert report["perPhoto"][0] == {"file": "bag.jpg", "check": None, "describe": None}


def test_a_changed_photo_stops_the_tool_before_any_ai_call(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace["photos"] / "face.jpg").write_bytes(PHOTOS["bag.jpg"])
    local = FakeLocal(judge)
    assert evaluate_vision.main(argv(workspace), local=local) == 1
    assert "does not match its sha256" in capsys.readouterr().err
    assert local.requests == []
    assert not workspace["out"].exists()


def test_an_undecodable_photo_stops_the_tool(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    broken = b"not a photo"
    (workspace["photos"] / "bag.jpg").write_bytes(broken)
    text = manifest(entry("bag.jpg", sha256=hashlib.sha256(broken).hexdigest()))
    workspace["manifest"].write_text(text, encoding="utf-8")
    assert evaluate_vision.main(argv(workspace), local=FakeLocal(judge)) == 1
    assert "cannot be decoded" in capsys.readouterr().err


def test_a_missing_photo_or_a_remote_ollama_stops_the_tool(
    workspace: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    (workspace["photos"] / "bag.jpg").unlink()
    assert evaluate_vision.main(argv(workspace)) == 1
    (workspace["photos"] / "bag.jpg").write_bytes(PHOTOS["bag.jpg"])
    remote = argv(workspace, "--ollama-url", "http://203.0.113.9:11434")
    assert evaluate_vision.main(remote) == 1
    assert capsys.readouterr().err.count("evaluation stopped") == 2


def test_the_tool_closes_the_ollama_it_built(
    workspace: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[str] = []
    monkeypatch.setattr(OllamaProvider, "close", lambda _self: closed.append("closed"))
    monkeypatch.setattr(
        OllamaProvider, "generate", lambda _self, _request: (_ for _ in ()).throw(DOWN)
    )
    monkeypatch.setattr(sys, "argv", ["evaluate_vision", *argv(workspace)])
    monkeypatch.delitem(sys.modules, "findback_backend.tools.evaluate_vision")
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("findback_backend.tools.evaluate_vision", run_name="__main__")
    assert stopped.value.code == 0
    assert closed == ["closed"]


def test_the_local_helper_builds_no_cloud_provider() -> None:
    local = FakeLocal(BAG)
    ai = _local_ai.local_routers(local)
    from findback_backend.ai.modes import AIMode

    for mode in AIMode:
        router = ai.for_mode(mode)
        assert router._cloud is None
    with pytest.raises(ValueError, match="cloud"):
        _local_ai.local_ollama(_local_ai.DEFAULT_OLLAMA_URL, vision_model="qwen3-vl:235b-cloud")
    built = _local_ai.local_ollama(_local_ai.DEFAULT_OLLAMA_URL, vision_model="v")
    assert built.models == ("v",)
    built.close()


def test_a_description_naming_a_person_is_withheld_and_counted(
    workspace: dict[str, Path],
) -> None:
    def hiker(request: AIRequest) -> str:
        if request.task == "sensitive_check":
            return json.dumps(SAFE)
        return json.dumps({**BAG, "title": "Hiker with backpack"})

    assert evaluate_vision.main(argv(workspace), local=FakeLocal(hiker)) == 0
    report = json.loads(workspace["out"].read_text("utf-8"))
    describe = report["results"]["describe"]
    assert describe["personTextWithheld"] == 2
    assert describe["personTextWithheldOnPersonPhotos"] == 1.0
    assert describe["mentionsPeople"] == 0  # nothing that names a person reaches the form
    assert report["perPhoto"][0]["describe"]["withheld"] == ["title"]
    assert report["perPhoto"][0]["describe"]["title"] == ""
