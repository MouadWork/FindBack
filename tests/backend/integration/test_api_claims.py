"""Claims over HTTP on the emulator."""

import pytest
from fastapi.testclient import TestClient

from tests.backend.integration._http import (
    ANSWERS,
    ITEM,
    call,
    claim,
    code,
    decide,
    new_key,
    post_item,
)
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER

pytestmark = pytest.mark.integration


def test_submit_list_and_view(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    claim_id = claim(api, CLAIMANT, item_id)
    mine = call(api, "GET", "/claims", CLAIMANT, params={"role": "claimant"}).json()["claims"]
    assert [c["id"] for c in mine] == [claim_id]
    assert "expectedDetails" not in mine[0]
    finder = call(api, "GET", "/claims", FINDER, params={"role": "finder"}).json()["claims"]
    assert [c["expectedDetails"] for c in finder] == [ITEM["expectedDetails"]]
    for viewer in (CLAIMANT, FINDER):
        view = call(api, "GET", f"/claims/{claim_id}", viewer)
        assert (view.status_code, view.json()["answers"]) == (200, ANSWERS["answers"])
        assert "claimantUid" not in view.json()


def test_strangers_get_404_for_a_claim(api: TestClient) -> None:
    claim_id = claim(api, CLAIMANT, post_item(api, FINDER))
    assert code(call(api, "GET", f"/claims/{claim_id}", ATTACKER)) == (404, "not_found")
    assert code(decide(api, ATTACKER, claim_id, "accepted")) == (404, "not_found")
    assert call(api, "GET", "/claims", ATTACKER, params={"role": "finder"}).json() == {"claims": []}


@pytest.mark.parametrize("params", [{}, {"role": "owner"}])
def test_role_is_required_and_checked(api: TestClient, params: dict[str, str]) -> None:
    assert code(call(api, "GET", "/claims", CLAIMANT, params=params)) == (422, "validation_failed")


def test_second_claim_is_claim_exists_and_a_replay_is_not(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    key = new_key()
    path = f"/items/{item_id}/claims"
    first = call(api, "POST", path, CLAIMANT, json=ANSWERS, key=key)
    replay = call(api, "POST", path, CLAIMANT, json=ANSWERS, key=key)
    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.headers["idempotent-replayed"] == "true"
    assert replay.json() == first.json()
    again = call(api, "POST", path, CLAIMANT, json=ANSWERS, key=new_key())
    assert code(again) == (409, "claim_exists")


def test_claim_rules_over_http(api: TestClient) -> None:
    found = post_item(api, FINDER)
    lost = post_item(api, CLAIMANT, type="lost", expectedDetails="")
    own = call(api, "POST", f"/items/{found}/claims", FINDER, json=ANSWERS, key=new_key())
    assert code(own) == (403, "forbidden")
    on_lost = call(api, "POST", f"/items/{lost}/claims", FINDER, json=ANSWERS, key=new_key())
    assert code(on_lost) == (409, "invalid_state")
    wrong_count = call(
        api, "POST", f"/items/{found}/claims", CLAIMANT, json={"answers": []}, key=new_key()
    )
    assert code(wrong_count) == (400, "invalid_request")
    missing = call(api, "POST", "/items/nope/claims", CLAIMANT, json=ANSWERS, key=new_key())
    assert code(missing) == (404, "not_found")
    forged = call(
        api,
        "POST",
        f"/items/{found}/claims",
        CLAIMANT,
        json={**ANSWERS, "finderUid": ATTACKER.uid},
        key=new_key(),
    )
    assert code(forged) == (422, "validation_failed")


def test_only_the_finder_decides_and_terminal_states_stay(api: TestClient) -> None:
    claim_id = claim(api, CLAIMANT, post_item(api, FINDER))
    assert code(decide(api, CLAIMANT, claim_id, "accepted")) == (403, "forbidden")
    accepted = decide(api, FINDER, claim_id, "accepted")
    assert (accepted.status_code, accepted.json()["status"]) == (200, "accepted")
    again = decide(api, FINDER, claim_id, "rejected")
    assert code(again) == (409, "invalid_state")
    chat = call(api, "GET", f"/chats/{claim_id}", CLAIMANT)
    assert (chat.status_code, chat.json()["status"]) == (200, "open")


def test_decision_replay_returns_the_stored_view(api: TestClient) -> None:
    claim_id = claim(api, CLAIMANT, post_item(api, FINDER))
    key = new_key()
    body = {"decision": "rejected"}
    path = f"/claims/{claim_id}/decision"
    first = call(api, "POST", path, FINDER, json=body, key=key)
    replay = call(api, "POST", path, FINDER, json=body, key=key)
    assert replay.json() == first.json()
    assert replay.headers["idempotent-replayed"] == "true"
    reused = call(api, "POST", path, FINDER, json={"decision": "accepted"}, key=key)
    assert code(reused) == (422, "idempotency_key_reused")
    assert code(call(api, "GET", f"/chats/{claim_id}", CLAIMANT)) == (404, "not_found")
