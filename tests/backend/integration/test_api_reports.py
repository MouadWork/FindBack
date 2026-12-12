"""Reports over HTTP on the emulator: create only."""

import pytest
from fastapi.testclient import TestClient

from tests.backend.integration._http import call, code, new_key, post_item, url
from tests.backend.unit.policies._samples import CLAIMANT

pytestmark = pytest.mark.integration

REPORT = {"targetType": "item", "targetId": "item1", "reason": "Looks like a scam listing"}


def test_signed_in_user_creates_a_report_once_per_key(api: TestClient) -> None:
    item_id = post_item(api, CLAIMANT, type="lost", expectedDetails="")
    body = {**REPORT, "targetId": item_id}
    key = new_key()
    first = call(api, "POST", "/reports", CLAIMANT, json=body, key=key)
    replay = call(api, "POST", "/reports", CLAIMANT, json=body, key=key)
    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.json() == first.json()
    assert replay.headers["idempotent-replayed"] == "true"


def test_reports_need_sign_in_a_key_and_a_valid_body(api: TestClient) -> None:
    assert code(api.post(url("/reports"), json=REPORT)) == (401, "unauthenticated")
    assert code(call(api, "POST", "/reports", CLAIMANT, json=REPORT)) == (
        400,
        "idempotency_key_required",
    )
    bad = call(
        api, "POST", "/reports", CLAIMANT, json={**REPORT, "targetType": "user"}, key=new_key()
    )
    assert code(bad) == (422, "validation_failed")


def test_reports_cannot_be_read_back(api: TestClient) -> None:
    for method in ("GET", "PUT", "DELETE"):
        assert api.request(method, url("/reports/abc")).status_code == 404
    assert code(call(api, "GET", "/reports", CLAIMANT)) == (405, "method_not_allowed")
