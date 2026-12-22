"""Item detection against the emulator (architecture section 8.6, V3).

The server detects objects on the approved thumbnail only, stores the result with the
item, keeps it on a replace without a thumbnail and replaces it with a new one. Person
boxes and unavailable results are never stored, and detection never changes a field the
user set.
"""

import base64

import pytest
from google.cloud import firestore

from findback_backend.domain.actor import Actor
from findback_backend.security.photo_tokens import issue_approval_token
from findback_backend.security.tokens import TokenSigner
from findback_backend.services.errors import ServiceError
from findback_backend.services.items import ItemService
from findback_contracts.detections import UNAVAILABLE, DetectionResult
from findback_contracts.enums import DetectionStatus, ItemCategory, PhotoCheckResult
from findback_contracts.errors import ErrorCode
from findback_contracts.items import ItemUpdateRequest
from tests.backend.integration._flows import CLAIMANT, FINDER, item_request, key
from tests.fakes.clock import FakeClock
from tests.fakes.detectors import FOUND, PERSON_BOX, ScriptedDetector
from tests.fakes.images import encoded, photo

pytestmark = pytest.mark.integration

JPEG = encoded(photo(64, 48))
THUMB = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode("ascii")
OTHER_JPEG = encoded(photo(48, 64))
OTHER_THUMB = "data:image/jpeg;base64," + base64.b64encode(OTHER_JPEG).decode("ascii")
SECOND = DetectionResult(
    status=DetectionStatus.OK, model="fake_yolox", model_sha256="0123456789ab", latency_ms=3
)


class Setup:
    def __init__(self, db: firestore.Client, detector: ScriptedDetector) -> None:
        self.db = db
        self.signer = TokenSigner({"k1": b"k" * 32}, "k1", clock=FakeClock())
        self.detector = detector
        self.items = ItemService(db, FakeClock(), self.signer, detector)

    def approval(self, jpeg: bytes = JPEG, actor: Actor = FINDER) -> str:
        return issue_approval_token(self.signer, actor.uid, jpeg, PhotoCheckResult.UNAVAILABLE)

    def create(self, **changes: object) -> str:
        return self.items.create(FINDER, item_request(**changes), key()).response.id

    def stored(self, item_id: str) -> dict[str, object]:
        data = self.db.collection("items").document(item_id).get().to_dict()
        assert data is not None
        return data


def _update(**changes: object) -> ItemUpdateRequest:
    data: dict[str, object] = {
        "title": "Black Earbuds Case (updated)",
        "category": "electronics",
        "color": "black",
        "description": "Found near the main science library steps.",
        "campusArea": "Science Library",
        "date": "2026-11-29",
        "status": "active",
    }
    return ItemUpdateRequest.model_validate(data | changes)


def test_the_approved_thumbnail_is_detected_and_stored(db: firestore.Client) -> None:
    setup = Setup(db, ScriptedDetector(people=(PERSON_BOX,)))
    item_id = setup.create(thumbnailDataUrl=THUMB, approvalToken=setup.approval())
    public = setup.items.get(None, item_id)
    assert public.detection == FOUND
    assert public.category is ItemCategory.ELECTRONICS  # the user's choice, not the hint
    assert setup.detector.seen == [(64, 48)]  # exactly the approved image
    stored = setup.stored(item_id)
    assert stored["detection"] == FOUND.model_dump(by_alias=True, mode="json")
    assert "person" not in str(stored)
    assert "people" not in str(stored)


def test_no_thumbnail_means_no_detection(db: firestore.Client) -> None:
    setup = Setup(db, ScriptedDetector())
    item_id = setup.create()
    assert setup.items.get(None, item_id).detection is None
    assert "detection" not in setup.stored(item_id)
    assert setup.detector.seen == []


@pytest.mark.parametrize(
    "token",
    ["t", "other-user", "other-image"],
)
def test_an_unapproved_thumbnail_is_never_detected(db: firestore.Client, token: str) -> None:
    setup = Setup(db, ScriptedDetector())
    tokens = {
        "t": "t",
        "other-user": setup.approval(actor=CLAIMANT),
        "other-image": setup.approval(OTHER_JPEG),
    }
    with pytest.raises(ServiceError) as info:
        setup.create(thumbnailDataUrl=THUMB, approvalToken=tokens[token])
    assert info.value.code is ErrorCode.THUMBNAIL_NOT_APPROVED
    assert setup.detector.seen == []


def test_an_unavailable_result_is_not_stored(db: firestore.Client) -> None:
    setup = Setup(db, ScriptedDetector(UNAVAILABLE))
    item_id = setup.create(thumbnailDataUrl=THUMB, approvalToken=setup.approval())
    assert setup.detector.seen == [(64, 48)]
    assert setup.items.get(None, item_id).detection is None
    assert "detection" not in setup.stored(item_id)


def test_an_approved_but_undecodable_thumbnail_is_saved_without_detection(
    db: firestore.Client,
) -> None:
    setup = Setup(db, ScriptedDetector())
    raw = b"\0\0\0"
    item_id = setup.create(
        thumbnailDataUrl="data:image/jpeg;base64,AAAA", approvalToken=setup.approval(raw)
    )
    assert setup.items.get(None, item_id).detection is None
    assert setup.detector.seen == []


def test_replace_keeps_or_replaces_the_detection(db: firestore.Client) -> None:
    setup = Setup(db, ScriptedDetector())
    item_id = setup.create(thumbnailDataUrl=THUMB, approvalToken=setup.approval())
    # No thumbnail: the stored thumbnail and its detection stay, without detecting again.
    kept = setup.items.replace(FINDER, item_id, _update())
    assert (kept.thumbnail_data_url, kept.detection) == (THUMB, FOUND)
    assert len(setup.detector.seen) == 1
    # A new approved thumbnail: detected again, and the new result replaces the old one.
    setup.detector.result = SECOND
    update = _update(thumbnailDataUrl=OTHER_THUMB, approvalToken=setup.approval(OTHER_JPEG))
    replaced = setup.items.replace(FINDER, item_id, update)
    assert replaced.detection == SECOND
    assert setup.detector.seen[-1] == (48, 64)
    assert setup.items.get(None, item_id).detection == SECOND


def test_a_new_thumbnail_without_objects_clears_the_old_detection(
    db: firestore.Client,
) -> None:
    setup = Setup(db, ScriptedDetector())
    item_id = setup.create(thumbnailDataUrl=THUMB, approvalToken=setup.approval())
    setup.detector.result = UNAVAILABLE
    update = _update(thumbnailDataUrl=OTHER_THUMB, approvalToken=setup.approval(OTHER_JPEG))
    assert setup.items.replace(FINDER, item_id, update).detection is None
    assert "detection" not in setup.stored(item_id)


def test_a_refused_replace_changes_no_detection(db: firestore.Client) -> None:
    setup = Setup(db, ScriptedDetector())
    item_id = setup.create(thumbnailDataUrl=THUMB, approvalToken=setup.approval())
    setup.detector.result = SECOND
    own = _update(thumbnailDataUrl=OTHER_THUMB, approvalToken=setup.approval(OTHER_JPEG, CLAIMANT))
    with pytest.raises(ServiceError):
        setup.items.replace(CLAIMANT, item_id, own)  # not their item
    assert setup.items.get(None, item_id).detection == FOUND
