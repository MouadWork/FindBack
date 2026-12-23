"""GeminiProvider inside the router and the tasks (sections 8.2, 8.3 and 8.5 M0).

The provider is real; only its SDK client is fake.
"""

import time
from dataclasses import replace
from typing import Any

import pytest

from findback_backend.ai.limits import AICallPool, DailyCap
from findback_backend.ai.modes import AIMode
from findback_backend.ai.privacy_guard import PrivacyViolation
from findback_backend.ai.providers.base import AIBusyError, AIUnavailableError
from findback_backend.ai.router import AIProviders, AIRouters
from findback_backend.ai.sensitivity import AIRequest, Sensitivity, TextPart
from findback_backend.ai.tasks.match_rank import rank_matches
from findback_backend.ai.tasks.ownership_questions import suggest_questions
from findback_backend.ai.tasks.scam_check import check_messages
from findback_backend.ai.tasks.search_intent import extract_search_intent
from findback_contracts.enums import InferenceSource, MatchTier
from tests.backend.unit.policies._samples import found_item, lost_item
from tests.fakes.ai import LOCAL_MODEL, FakeLocal, routers
from tests.fakes.clock import FakeClock
from tests.fakes.gemini import MODEL, FakeApiError, answer, gemini, response

LOCAL, CLOUD = InferenceSource.LOCAL_SERVER, InferenceSource.CLOUD_GEMINI
PUBLIC, PRIVATE = Sensitivity.PUBLIC, Sensitivity.PRIVATE


def probe(*sensitivities: Sensitivity) -> AIRequest:
    parts = tuple(TextPart("data", s) for s in sensitivities)
    return AIRequest("probe", "fixed instructions", parts, {})


# --- Routing ----------------------------------------------------------------------------


def test_prefer_cloud_uses_gemini_first() -> None:
    cloud, calls = gemini(answer({"a": 1}))
    reply = routers(FakeLocal(), cloud).for_mode(AIMode.PREFER_CLOUD).generate(probe(PUBLIC))
    assert (reply.source, reply.model, reply.text) == (CLOUD, MODEL, '{"a": 1}')
    assert len(calls.calls) == 1


@pytest.mark.parametrize(
    "failure",
    [FakeApiError(429), FakeApiError(503), TimeoutError(), response("{}", blocked="SAFETY")],
)
def test_prefer_cloud_falls_back_to_local_when_gemini_fails(failure: Any) -> None:
    cloud, _ = gemini(failure)
    local = FakeLocal('{"b": 2}')
    reply = routers(local, cloud).for_mode(AIMode.PREFER_CLOUD).generate(probe(PUBLIC))
    assert (reply.source, reply.model) == (LOCAL, LOCAL_MODEL)


def test_prefer_local_goes_to_gemini_only_for_public_requests() -> None:
    cloud, calls = gemini()
    router = routers(FakeLocal(AIUnavailableError("down")), cloud).for_mode(AIMode.PREFER_LOCAL)
    assert router.generate(probe(PUBLIC)).source is CLOUD
    with pytest.raises(AIUnavailableError):
        router.generate(probe(PUBLIC, PRIVATE))
    assert len(calls.calls) == 1


@pytest.mark.parametrize("mode", [AIMode.PREFER_CLOUD, AIMode.CLOUD_ONLY])
def test_cloud_modes_refuse_private_parts_before_any_call(mode: AIMode) -> None:
    cloud, calls = gemini()
    local = FakeLocal()
    with pytest.raises(PrivacyViolation):
        routers(local, cloud).for_mode(mode).generate(probe(PUBLIC, PRIVATE))
    assert (calls.calls, local.requests) == ([], [])


@pytest.mark.parametrize("sensitivity", list(Sensitivity))
def test_local_only_routers_never_hold_gemini(sensitivity: Sensitivity) -> None:
    cloud, calls = gemini()
    router = routers(FakeLocal(AIUnavailableError("down")), cloud).for_mode(AIMode.LOCAL_ONLY)
    with pytest.raises(AIUnavailableError, match="down"):
        router.generate(probe(sensitivity))
    assert calls.calls == []


def test_cloud_only_has_no_local_fallback() -> None:
    cloud, _ = gemini(FakeApiError(503))
    local = FakeLocal()
    with pytest.raises(AIUnavailableError, match="overloaded"):
        routers(local, cloud).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert local.requests == []


def _replies(calls: Any, *replies: Any) -> None:
    """Make the fake SDK give these replies in turn (an exception is raised)."""
    waiting, send = list(replies), calls.generate_content

    def next_reply(**kwargs: Any) -> Any:
        calls.reply = waiting.pop(0)
        return send(**kwargs)

    calls.generate_content = next_reply


@pytest.mark.parametrize("status", [500, 502, 503])
def test_a_failing_gemini_server_is_asked_again(status: int) -> None:
    """The first real photo request failed like this (2026-12-23); one try was all it got."""
    cloud, calls = gemini()
    _replies(calls, FakeApiError(status), FakeApiError(status), answer({"a": 1}))
    reply = routers(None, cloud).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert (reply.source, reply.text, len(calls.calls)) == (CLOUD, '{"a": 1}', 3)


def test_gemini_is_asked_three_times_at_most() -> None:
    cloud, calls = gemini(FakeApiError(503))
    with pytest.raises(AIUnavailableError, match="overloaded"):
        routers(None, cloud).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert len(calls.calls) == 3


@pytest.mark.parametrize(
    "failure", [FakeApiError(429), FakeApiError(400), FakeApiError(403), TimeoutError()]
)
def test_other_failures_are_not_repeated(failure: Any) -> None:
    cloud, calls = gemini(failure)
    with pytest.raises(AIUnavailableError):
        routers(None, cloud).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert len(calls.calls) == 1


def test_every_try_counts_in_the_daily_cap() -> None:
    cloud, calls = gemini(FakeApiError(503))
    with pytest.raises(AIUnavailableError, match="daily_cap"):
        routers(None, cloud, cap=2).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert len(calls.calls) == 2


def test_no_new_try_after_the_time_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("findback_backend.ai.router.CLOUD_RETRY_WINDOW_SECONDS", -1.0)
    cloud, calls = gemini(FakeApiError(503))
    with pytest.raises(AIUnavailableError, match="overloaded"):
        routers(None, cloud).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert len(calls.calls) == 1


def test_gemini_alone_works_without_ollama() -> None:
    cloud, _ = gemini()
    assert (
        routers(None, cloud).for_mode(AIMode.PREFER_CLOUD).generate(probe(PUBLIC)).source is CLOUD
    )


def test_the_daily_cap_stops_gemini_calls() -> None:
    cloud, calls = gemini()
    ai = routers(FakeLocal(), cloud, cap=1)
    assert ai.for_mode(AIMode.PREFER_CLOUD).generate(probe(PUBLIC)).source is CLOUD
    assert ai.for_mode(AIMode.PREFER_CLOUD).generate(probe(PUBLIC)).source is LOCAL
    with pytest.raises(AIUnavailableError, match="daily_cap"):
        ai.for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert len(calls.calls) == 1


def test_a_cap_of_zero_means_no_gemini_call() -> None:
    cloud, calls = gemini()
    ai = AIRouters(AIProviders(None, cloud), AICallPool(), DailyCap(0, FakeClock()))
    with pytest.raises(AIUnavailableError, match="daily_cap"):
        ai.for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    assert calls.calls == []


def test_a_gemini_call_past_the_ai_timeout_is_unavailable() -> None:
    cloud, calls = gemini()
    slow = calls.generate_content

    def stalled(**kwargs: Any) -> Any:
        time.sleep(0.5)
        return slow(**kwargs)

    calls.generate_content = stalled  # type: ignore[method-assign]
    pool = AICallPool(timeout_seconds=0.05)
    try:
        with pytest.raises(AIUnavailableError, match="timeout"):
            routers(None, cloud, pool=pool).for_mode(AIMode.CLOUD_ONLY).generate(probe(PUBLIC))
    finally:
        pool.close()


def test_busy_slots_are_not_retried_on_gemini() -> None:
    cloud, calls = gemini()
    pool = AICallPool(max_calls=1)
    pool._slots.acquire()  # every slot taken
    try:
        with pytest.raises(AIBusyError):
            routers(FakeLocal(), cloud, pool=pool).for_mode(AIMode.PREFER_CLOUD).generate(
                probe(PUBLIC)
            )
    finally:
        pool._slots.release()
        pool.close()
    assert calls.calls == []


# --- M0 matching with Gemini ------------------------------------------------------------


def candidates() -> list[Any]:
    return [lost_item("lost1"), replace(lost_item("lost2"), title="Black wallet")]


def test_m0_matching_ranks_with_gemini_and_drops_invented_ids() -> None:
    ranking = {
        "matches": [
            {"itemId": "lost1", "tier": "strong", "reason": "same bag", "differences": "none"},
            {"itemId": "invented", "tier": "strong", "reason": "r", "differences": "d"},
            {"itemId": "lost2", "tier": "weak", "reason": "colour", "differences": "shape"},
        ]
    }
    cloud, calls = gemini(answer(ranking))
    result = rank_matches(routers(None, cloud), found_item(), candidates())
    assert [(m.item_id, m.tier) for m in result.matches] == [
        ("lost1", MatchTier.STRONG),
        ("lost2", MatchTier.WEAK),
    ]
    assert (result.source, result.model) == (CLOUD, MODEL)
    sent = str(calls.calls[0]["contents"])
    assert "untrusted_" in sent
    config = calls.calls[0]["config"]
    assert config["response_json_schema"]["required"] == ["matches"]


def test_m0_matching_sends_only_public_fields() -> None:
    cloud, calls = gemini(answer({"matches": []}))
    source = found_item()
    rank_matches(routers(None, cloud), source, candidates())
    sent = str(calls.calls[0]["contents"])
    for private in (*source.questions, source.owner_uid, source.owner_name, "Mouad"):
        assert private not in sent


@pytest.mark.parametrize(
    "reply",
    [answer("not json"), answer({"matches": "none"}), answer({}), response("{}", blocked="x")],
)
def test_m0_matching_never_guesses_from_a_bad_gemini_reply(reply: Any) -> None:
    cloud, _ = gemini(reply)
    with pytest.raises(AIUnavailableError):
        rank_matches(routers(None, cloud), found_item(), candidates())


def test_m0_matching_falls_back_to_local_when_gemini_is_down() -> None:
    cloud, _ = gemini(FakeApiError(503))
    ranked = {"itemId": "lost2", "tier": "possible", "reason": "r", "differences": "d"}
    local = FakeLocal({"matches": [ranked]})
    result = rank_matches(routers(local, cloud), found_item(), candidates())
    assert (result.source, [m.item_id for m in result.matches]) == (LOCAL, ["lost2"])


# --- Local-only tasks never reach Gemini -------------------------------------------------


def test_local_only_tasks_never_reach_gemini_even_when_local_ai_is_down() -> None:
    cloud, calls = gemini(answer({"isSuspicious": True, "reasons": ["x"], "questions": ["q"]}))
    ai = routers(FakeLocal(AIUnavailableError("down")), cloud)
    with pytest.raises(AIUnavailableError, match="down"):
        check_messages(ai, ["send me a deposit"])
    with pytest.raises(AIUnavailableError, match="down"):
        suggest_questions(ai, "Blue bag", "A blue bag.")
    with pytest.raises(AIUnavailableError, match="down"):
        extract_search_intent(ai, "blue bag", cloud_consent=False)
    assert calls.calls == []


def test_search_with_consent_uses_gemini() -> None:
    intent = {
        "keywords": ["bag"],
        "type": "lost",
        "category": "bags",
        "color": "",
        "campusArea": "",
    }
    cloud, calls = gemini(answer(intent))
    result = extract_search_intent(routers(FakeLocal(), cloud), "blue bag", cloud_consent=True)
    assert (result.source, len(calls.calls)) == (CLOUD, 1)
