"""AI endpoints on the emulator: the real queries, and what real documents put in a prompt."""

import pytest
from fastapi.testclient import TestClient

from findback_backend.ai.router import AIProviders
from findback_backend.api.container import ServiceContainer
from findback_backend.main import create_app
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.messages import MessageRepository
from findback_backend.settings import Environment
from findback_contracts.enums import ItemStatus, ItemType
from tests._factories import settings_for
from tests.backend.integration._flows import accepted_chat, found_item, key
from tests.backend.integration._http import ITEM, call, claim, code, decide, post_item, send
from tests.backend.integration.conftest import Services
from tests.backend.unit.policies._samples import ATTACKER, CLAIMANT, FINDER
from tests.fakes.actors import FakeVerifier
from tests.fakes.ai import FakeCloud, FakeLocal, text_of

pytestmark = pytest.mark.integration

SECRET, ANSWER = "marker-secret-detail", "marker-claim-answer"


def test_newest_active_items_of_one_type(svc: Services) -> None:
    ids = []
    for _ in range(4):
        ids.append(found_item(svc))
        svc.clock.advance(1000)
    found_item(svc, type="lost")
    svc.client.collection("items").document(ids[3]).update({"status": "returned"})
    svc.client.collection("items").document("broken").set(
        {"type": "found", "status": "active", "createdAt": 1}
    )
    repository = ItemRepository(svc.client)
    assert [i.id for i in repository.newest_active(ItemType.FOUND, 2)] == [ids[2], ids[1]]
    everything = repository.newest_active(ItemType.FOUND, 20)
    assert [i.id for i in everything] == [ids[2], ids[1], ids[0]]
    assert {i.status for i in everything} == {ItemStatus.ACTIVE}


def test_newest_messages_are_the_last_ones_in_order(svc: Services, api: TestClient) -> None:
    _item, chat_id = accepted_chat(svc)
    for number in range(5):
        assert send(api, FINDER, chat_id, f"m{number}").status_code == 201
        svc.clock.advance(1000)
    messages = svc.client.collection("chats").document(chat_id).collection("messages")
    messages.document("broken").set({"createdAt": svc.clock.now_ms()})
    repository = MessageRepository(svc.client)
    assert [m.text for m in repository.newest(chat_id)] == [f"m{n}" for n in range(5)]
    assert [m.text for m in repository.newest(chat_id, 3)] == ["m3", "m4"]


def test_no_prompt_ever_holds_a_secret_or_a_claim_answer(svc: Services) -> None:
    scam = {"isSuspicious": False, "reasons": []}
    local = FakeLocal({**scam, "questions": ["q"], "keywords": ["bag"], "likelihood": 7})
    cloud = FakeCloud({"keywords": ["bag"], "likelihood": 7})
    settings = settings_for(Environment.TEST)
    app = create_app(
        settings,
        verifier=FakeVerifier([FINDER, CLAIMANT, ATTACKER]),
        services=ServiceContainer(
            settings,
            client_factory=lambda _settings: svc.client,
            clock=svc.clock,
            token_signer=svc.signer,
            ai_providers=AIProviders(local, cloud),
        ),
        token_signer=svc.signer,
    )
    api = TestClient(app)
    item_id = post_item(api, FINDER, expectedDetails=SECRET, questions=["marker-question?"])
    lost_id = post_item(api, CLAIMANT, type="lost", questions=[], expectedDetails=SECRET)
    claimed = call(
        api, "POST", f"/items/{item_id}/claims", CLAIMANT, json={"answers": [ANSWER]}, key=key()
    )
    chat_id = claimed.json()["id"]
    assert decide(api, FINDER, chat_id, "accepted").status_code == 200
    send(api, CLAIMANT, chat_id, "Hello, it is mine")

    consent = {"cloudConsent": True}
    ranked = call(api, "POST", f"/items/{item_id}/matches", json=consent)
    checked = call(api, "POST", f"/chats/{chat_id}/scam-check", FINDER)
    asked = call(api, "POST", "/ai/ownership-questions", FINDER, json={"title": ITEM["title"]})
    searched = call(api, "POST", "/search/intent", json={"query": "earbuds"})
    assert [r.status_code for r in (ranked, checked, asked, searched)] == [200] * 4
    assert (ranked.json()["source"], checked.json()["source"]) == ("CLOUD_GEMINI", "LOCAL_SERVER")
    assert [m["itemId"] for m in ranked.json()["matches"]] == [lost_id]
    assert code(call(api, "POST", f"/chats/{chat_id}/scam-check", ATTACKER)) == (404, "not_found")

    assert (len(local.requests), len(cloud.requests)) == (3, 1)
    sent = "\n".join(text_of(request) for request in local.requests + cloud.requests)
    assert lost_id in sent
    assert "Hello, it is mine" in sent
    assert "marker" not in sent
    for person in (FINDER, CLAIMANT):
        assert person.uid not in sent


def test_without_providers_the_endpoints_use_their_fallbacks(api: TestClient) -> None:
    item_id = post_item(api, FINDER)
    chat_id = claim(api, CLAIMANT, item_id)
    assert decide(api, FINDER, chat_id, "accepted").status_code == 200
    send(api, CLAIMANT, chat_id, "Hello")
    assert call(api, "POST", f"/items/{item_id}/matches").json()["matches"] == []
    post_item(api, CLAIMANT, type="lost")
    unavailable = call(api, "POST", f"/items/{item_id}/matches")
    assert code(unavailable) == (503, "matching_unavailable")
    unchecked = call(api, "POST", f"/chats/{chat_id}/scam-check", FINDER).json()
    assert unchecked["riskLevel"] is None


def test_the_simple_match_works_without_any_ai(api: TestClient) -> None:
    """Section 8.5, B1: its own endpoint and label; the AI ranking still says unavailable."""
    found_id = post_item(api, FINDER, expectedDetails=SECRET)
    lost_id = post_item(
        api,
        CLAIMANT,
        type="lost",
        title="Black wireless earbuds",
        description="Lost them in their black case.",
        campusArea="Library",
        date="2026-11-27",
        questions=[],
        expectedDetails=SECRET,
    )
    bottle = {"title": "Blue water bottle", "category": "other", "color": "blue"}
    bottle |= {"description": "Steel bottle, dented lid.", "campusArea": "Gym"}
    post_item(api, CLAIMANT, type="lost", questions=[], **bottle)  # unrelated: not listed
    deleted = post_item(api, CLAIMANT, type="lost", questions=[])  # the same earbuds, gone
    assert call(api, "DELETE", f"/items/{deleted}", CLAIMANT).status_code == 204

    simple = call(api, "GET", f"/items/{found_id}/matches/simple")
    assert simple.status_code == 200
    body = simple.json()
    assert body["method"] == "simple_attribute_match"
    assert [match["itemId"] for match in body["matches"]] == [lost_id]
    match = body["matches"][0]
    assert match["title"] == "Black wireless earbuds"
    assert match["sameCategory"] is True
    assert match["sharedWords"] == ["black", "case", "earbud", "wireless"]
    assert (match["sameColor"], match["sameCampusArea"], match["daysAfterLoss"]) == (True, True, 1)
    assert match["datesFit"] is True
    assert "source" not in body
    assert "model" not in body
    assert "marker" not in simple.text

    assert code(call(api, "POST", f"/items/{found_id}/matches")) == (503, "matching_unavailable")
    assert code(call(api, "GET", "/items/missing/matches/simple")) == (404, "not_found")
