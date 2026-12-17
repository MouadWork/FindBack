"""Document <-> domain mapping: original field names, lenient reads, strict writes."""

from dataclasses import replace
from typing import Any

import pytest

from findback_backend.repositories.mappers import (
    chat_from_doc,
    chat_to_doc,
    claim_from_doc,
    claim_to_doc,
    item_from_doc,
    item_to_doc,
    message_from_doc,
    message_to_doc,
    report_from_doc,
    report_to_doc,
    secret_from_doc,
    secret_to_doc,
)
from tests.backend.unit.policies._samples import (
    chat,
    claim,
    found_item,
    message,
    report,
    secret,
)
from tests.fakes.detectors import FOUND

ITEM_FIELDS = {
    "ownerUid",
    "ownerName",
    "type",
    "title",
    "category",
    "color",
    "description",
    "campusArea",
    "date",
    "status",
    "questions",
    "createdAt",
    "updatedAt",
}


def test_item_round_trip_uses_original_field_names() -> None:
    item = found_item()
    doc = item_to_doc(item)
    assert set(doc) == ITEM_FIELDS
    assert item_from_doc(item.id, doc) == item


def test_item_thumbnail_written_only_when_set() -> None:
    item = replace(found_item(), thumbnail_data_url="data:image/jpeg;base64,AAAA")
    doc = item_to_doc(item)
    assert doc["thumbnailDataUrl"] == "data:image/jpeg;base64,AAAA"
    assert item_from_doc(item.id, doc) == item


def test_item_detection_is_stored_with_camel_case_fields_only_when_set() -> None:
    """Section 8.6: the server's detection on the approved thumbnail, never a person."""
    item = replace(found_item(), detection=FOUND)
    doc = item_to_doc(item)
    assert set(doc) == ITEM_FIELDS | {"detection"}
    assert doc["detection"]["modelSha256"] == "0123456789ab"
    assert doc["detection"]["objects"][0]["categoryHint"] == "bags"
    assert doc["detection"]["suggestedCategory"] == "bags"
    assert item_from_doc(item.id, doc) == item
    assert "detection" not in item_to_doc(found_item())


@pytest.mark.parametrize(
    "stored",
    [
        "not a mapping",
        {"status": "ok"},  # no model, checksum or latency
        {"status": "unavailable", "objects": [{"label": "cup"}]},
        {"status": "ok", "model": "m", "modelSha256": "0123456789ab", "latencyMs": 1,
         "objects": [{"label": "person", "confidence": 0.9,
                      "box": {"x": 0, "y": 0, "width": 1, "height": 1}}]},
    ],
)  # fmt: skip
def test_an_unreadable_stored_detection_is_dropped_and_the_item_kept(stored: object) -> None:
    item = found_item()
    doc = item_to_doc(item) | {"detection": stored}
    assert item_from_doc(item.id, doc) == item  # detection None, nothing else lost


def test_item_read_ignores_unknown_fields_and_defaults_questions() -> None:
    doc = item_to_doc(found_item())
    del doc["questions"]
    doc["legacyField"] = 1
    read = item_from_doc("found1", doc)
    assert read is not None
    assert read.questions == ()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ownerUid", None),
        ("title", 5),
        ("status", "lost-forever"),
        ("type", None),
        ("createdAt", "yesterday"),
        ("createdAt", True),
        ("createdAt", 1.5),
        ("questions", "not a list"),
        ("questions", ["ok", 3]),
        ("thumbnailDataUrl", 7),
    ],
)
def test_item_with_bad_field_is_unreadable(field: str, value: Any) -> None:
    doc = item_to_doc(found_item())
    if value is None:
        doc.pop(field)
    else:
        doc[field] = value
    assert item_from_doc("found1", doc) is None


def test_missing_document_reads_as_none() -> None:
    assert item_from_doc("x", None) is None
    assert secret_from_doc(None) is None
    assert claim_from_doc("x", None) is None
    assert chat_from_doc("x", None) is None
    assert message_from_doc("x", None) is None
    assert report_from_doc("x", None) is None


def test_secret_round_trip() -> None:
    s = secret()
    doc = secret_to_doc(s)
    assert set(doc) == {"itemId", "ownerUid", "expectedDetails", "updatedAt"}
    assert secret_from_doc(doc) == s
    assert secret_from_doc({**doc, "expectedDetails": None}) is None


def test_claim_round_trip_and_bad_status() -> None:
    c = claim()
    doc = claim_to_doc(c)
    assert claim_from_doc(c.id, doc) == c
    assert claim_from_doc(c.id, {**doc, "status": "approved"}) is None
    del doc["answers"]
    read = claim_from_doc(c.id, doc)
    assert read is not None
    assert read.answers == ()


def test_chat_round_trip_and_blocked_by() -> None:
    ch = chat()
    doc = chat_to_doc(ch)
    assert "blockedBy" not in doc
    assert chat_from_doc(ch.id, doc) == ch
    blocked = replace(ch, blocked_by=ch.claimant_uid)
    assert chat_from_doc(ch.id, chat_to_doc(blocked)) == blocked


@pytest.mark.parametrize("participants", [[], ["a"], ["a", "b", "c"], ["a", 1]])
def test_chat_needs_exactly_two_participants(participants: list[Any]) -> None:
    doc = {**chat_to_doc(chat()), "participants": participants}
    assert chat_from_doc("c", doc) is None


def test_message_and_report_round_trip() -> None:
    m = message()
    assert message_from_doc(m.id, message_to_doc(m)) == m
    r = report()
    doc = report_to_doc(r)
    assert set(doc) == {"reporterUid", "targetType", "targetId", "reason", "createdAt"}
    assert report_from_doc(r.id, doc) == r
    assert report_from_doc(r.id, {**doc, "targetType": "planet"}) is None
