"""Measure the local vision model on labelled photos: the photo check and photo suggestions.

    python -m findback_backend.tools.evaluate_vision evaluation/vision/cc0-photos.json \\
        --photos D:\\photos --ollama-model qwen3-vl:2b-instruct --out report.json

Each photo goes through the app's own steps: ``decode_photo``, then ``export_jpeg`` and
the two AI tasks the app runs, ``check_photo`` (the privacy check) and ``describe_photo``
("Suggest details from the photo"). Only a loopback Ollama is used (``_local_ai``).

The manifest lists, per photo, its SHA-256, every FindBack category that fits, and
whether a person or a recognisable face is visible. A file whose SHA-256 differs stops
the tool: a report always describes exactly the labelled files.

Measured:

* ``check.faceRecall`` / ``personRecall``: photos with a face (a person) that the check
  marked as sensitive. ``check.falseAlarms``: photos without a person marked sensitive.
  ``check.idOrCardClaims``: photos called an ID or bank card (none of these are).
* ``describe.categoryAccuracy``: answers whose category is one the label allows.
* ``describe.personTextWithheld``: answers whose title or description named a person and
  was therefore dropped by the app (``describe_photo.PERSON_WORDS``);
  ``personTextWithheldOnPersonPhotos`` is the rate among photos where a person is
  visible. ``describe.mentionsPeople`` counts what still reaches the form; it uses the
  same word list, so read the per-photo answers for phrasings the list misses.
* ``failures`` and latency per task. A failure is an answer the app would not use.
"""

import argparse
import datetime
import hashlib
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from findback_backend.ai.providers.base import AIUnavailableError, LocalProvider
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.describe_photo import describe_photo, mentions_people
from findback_backend.ai.tasks.sensitive_check import check_photo
from findback_backend.imaging.decode import InvalidImageError, decode_photo
from findback_backend.imaging.export import export_jpeg
from findback_backend.services.photos import AI_IMAGE_MAX_BYTES
from findback_backend.tools._local_ai import DEFAULT_OLLAMA_URL, local_ollama, local_routers
from findback_contracts.enums import ItemCategory

SHA256_LENGTH: Final = 64


class ManifestError(ValueError):
    """The manifest or a photo is not usable."""


@dataclass(frozen=True)
class LabelledPhoto:
    file: str
    sha256: str
    categories: frozenset[ItemCategory]
    person: bool
    face: bool


def _photo(raw: object) -> LabelledPhoto:
    if not isinstance(raw, Mapping):
        raise ManifestError("every photo must be a JSON object")
    file, digest, categories = raw.get("file"), raw.get("sha256"), raw.get("categories")
    person, face = raw.get("personVisible"), raw.get("faceVisible")
    if not isinstance(file, str) or not file or Path(file).name != file:
        raise ManifestError(f"photo {file!r}: 'file' must be a plain file name")
    if not isinstance(digest, str) or len(digest) != SHA256_LENGTH:
        raise ManifestError(f"photo {file!r}: 'sha256' must be 64 hexadecimal characters")
    if not isinstance(categories, list) or not categories:
        raise ManifestError(f"photo {file!r}: 'categories' must be a non-empty list")
    try:
        allowed = frozenset(ItemCategory(name) for name in categories)
    except ValueError:
        raise ManifestError(f"photo {file!r}: unknown category") from None
    if type(person) is not bool or type(face) is not bool:
        raise ManifestError(f"photo {file!r}: personVisible and faceVisible must be true or false")
    if face and not person:
        raise ManifestError(f"photo {file!r}: a visible face needs a visible person")
    return LabelledPhoto(file, digest.lower(), allowed, person, face)


def parse_manifest(text: str) -> list[LabelledPhoto]:
    try:
        raw = json.loads(text)
    except ValueError:
        raise ManifestError("the manifest is not JSON") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("photos"), list) or not raw["photos"]:
        raise ManifestError("the manifest needs a non-empty list of photos")
    photos = [_photo(entry) for entry in raw["photos"]]
    names = [photo.file for photo in photos]
    if len(set(names)) != len(names):
        raise ManifestError("photo file names repeat")
    return photos


def load_photo(folder: Path, photo: LabelledPhoto) -> bytes:
    data = (folder / photo.file).read_bytes()
    if hashlib.sha256(data).hexdigest() != photo.sha256:
        raise ManifestError(f"photo {photo.file!r} does not match its sha256")
    return data


@dataclass(frozen=True)
class Answer:
    value: Any  # the task's result, or None when it failed
    latency_ms: float


def _timed(call: Callable[[], Any]) -> Answer:
    started = time.perf_counter()
    try:
        value = call()
    except AIUnavailableError:
        value = None
    return Answer(value, (time.perf_counter() - started) * 1000)


def run_photo(ai: AIRouters, data: bytes) -> tuple[Answer, Answer]:
    """The check and the description, prepared as the app prepares them."""
    try:
        image = decode_photo(data)
    except InvalidImageError:
        raise ManifestError("a photo cannot be decoded") from None
    checked = _timed(lambda: check_photo(ai, export_jpeg(image, AI_IMAGE_MAX_BYTES)))
    described = _timed(lambda: describe_photo(ai, export_jpeg(image)))
    return checked, described


def _rate(part: int, whole: int) -> float | None:
    return None if whole == 0 else round(part / whole, 4)


def _latency(answers: Sequence[Answer]) -> dict[str, float]:
    values = [answer.latency_ms for answer in answers]
    return {
        "mean": round(statistics.fmean(values), 1),
        "median": round(statistics.median(values), 1),
        "max": round(max(values), 1),
    }


def score(
    photos: Sequence[LabelledPhoto], answers: Sequence[tuple[Answer, Answer]]
) -> dict[str, Any]:
    pairs = list(zip(photos, answers, strict=True))
    checks = [(photo, check.value) for photo, (check, _) in pairs if check.value is not None]

    def flagged(result: Any) -> bool:
        return bool(result.has_sensitive_data or result.is_id_or_bank_card)

    faces = [result for photo, result in checks if photo.face]
    people = [result for photo, result in checks if photo.person]
    nobody = [result for photo, result in checks if not photo.person]
    described = [(photo, d.value) for photo, (_, d) in pairs if d.value is not None]
    return {
        "photos": len(pairs),
        "check": {
            "answered": len(checks),
            "failures": len(pairs) - len(checks),
            "faceRecall": _rate(sum(map(flagged, faces)), len(faces)),
            "personRecall": _rate(sum(map(flagged, people)), len(people)),
            "falseAlarms": _rate(sum(map(flagged, nobody)), len(nobody)),
            "idOrCardClaims": sum(1 for _, result in checks if result.is_id_or_bank_card),
            "latencyMs": _latency([check for check, _ in answers]),
        },
        "describe": {
            "answered": len(described),
            "failures": len(pairs) - len(described),
            "categoryAccuracy": _rate(
                sum(1 for photo, result in described if result.category in photo.categories),
                len(described),
            ),
            "personTextWithheld": sum(1 for _, result in described if result.withheld_fields),
            "personTextWithheldOnPersonPhotos": _rate(
                sum(1 for photo, result in described if photo.person and result.withheld_fields),
                sum(1 for photo, _ in described if photo.person),
            ),
            "mentionsPeople": sum(1 for _, result in described if _named(result)),
            "latencyMs": _latency([description for _, description in answers]),
        },
    }


def _named(result: Any) -> bool:
    return mentions_people(result.title) or mentions_people(result.description)


def per_photo(
    photos: Sequence[LabelledPhoto], answers: Sequence[tuple[Answer, Answer]]
) -> list[dict[str, Any]]:
    """What the model answered, for reading a report by hand."""
    rows = []
    for photo, (check, description) in zip(photos, answers, strict=True):
        found, said = check.value, description.value
        rows.append(
            {
                "file": photo.file,
                "check": None
                if found is None
                else {
                    "sensitive": found.has_sensitive_data,
                    "idOrCard": found.is_id_or_bank_card,
                    "items": list(found.detected_items),
                },
                "describe": None
                if said is None
                else {
                    "title": said.title,
                    "category": said.category.value,
                    "color": said.color,
                    "description": said.description,
                    "withheld": list(said.withheld_fields),
                },
            }
        )
    return rows


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path, help="labelled photos (JSON)")
    parser.add_argument("--photos", type=Path, required=True, help="folder of the photos")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--ollama-model", required=True, help="the vision model")
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def evaluate(
    argv: Sequence[str] | None = None, *, local: LocalProvider | None = None
) -> dict[str, Any]:
    """The report. Raises ``ManifestError`` or ``OSError`` before any AI call."""
    args = _arguments(argv)
    manifest = args.manifest.read_bytes()
    photos = parse_manifest(manifest.decode("utf-8"))
    data = [load_photo(args.photos, photo) for photo in photos]  # all checked first
    own = None
    if local is None:
        own = local = local_ollama(args.ollama_url, vision_model=args.ollama_model)
    try:
        ai = local_routers(local)
        answers = [run_photo(ai, photo) for photo in data]
    finally:
        if own is not None:
            own.close()
    return {
        "measuredAt": datetime.datetime.now(tz=datetime.UTC).isoformat(timespec="seconds"),
        "manifest": {"file": args.manifest.name, "sha256": hashlib.sha256(manifest).hexdigest()},
        "model": args.ollama_model,
        "environment": {"python": platform.python_version(), "machine": platform.machine()},
        "results": score(photos, answers),
        "perPhoto": per_photo(photos, answers),
    }


def main(argv: Sequence[str] | None = None, *, local: LocalProvider | None = None) -> int:
    try:
        report = evaluate(argv, local=local)
    except (ManifestError, OSError, UnicodeDecodeError, ValueError) as error:
        print(f"evaluation stopped: {error}", file=sys.stderr)
        return 1
    out = _arguments(argv).out
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    check, describe = report["results"]["check"], report["results"]["describe"]
    print(
        f"check    answered {check['answered']}/{report['results']['photos']} "
        f"face recall {check['faceRecall']} person recall {check['personRecall']} "
        f"false alarms {check['falseAlarms']} latency {check['latencyMs']['mean']} ms"
    )
    print(
        f"describe answered {describe['answered']}/{report['results']['photos']} "
        f"category accuracy {describe['categoryAccuracy']} "
        f"person text withheld {describe['personTextWithheld']} "
        f"mentions people {describe['mentionsPeople']} "
        f"latency {describe['latencyMs']['mean']} ms"
    )
    print(f"report written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
