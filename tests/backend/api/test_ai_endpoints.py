"""The AI endpoints over HTTP, with fake providers and without Firestore (section 7.1)."""

import json
import logging
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2
from pydantic import SecretStr

from findback_backend.ai.providers import gemini as gemini_module
from findback_backend.ai.providers.base import CloudProvider, LocalProvider
from findback_backend.ai.router import AIProviders
from findback_backend.ai.sensitivity import AIRequest, ImagePart
from findback_backend.ai.tasks import match_rank
from findback_backend.api.container import ServiceContainer
from findback_backend.api.rate_limit import USER_LIMIT
from findback_backend.domain.actor import Actor
from findback_backend.domain.models import Chat, ChatMessage, Item
from findback_backend.main import create_app
from findback_backend.repositories.chats import ChatRepository
from findback_backend.repositories.items import ItemRepository
from findback_backend.repositories.messages import MessageRepository
from findback_backend.safety.static_tips import (
    STATIC_CHAT_SAFETY_TIPS,
    STATIC_QUESTION_TEMPLATES,
)
from findback_backend.security.photo_tokens import THUMBNAIL_PREFIX
from findback_backend.settings import GEMINI_MODEL_DEFAULT, Environment
from findback_contracts.enums import ItemStatus, ItemType
from tests._factories import settings_for
from tests.backend.unit.policies._samples import (
    ATTACKER,
    CLAIMANT,
    FINDER,
    chat,
    found_item,
    lost_item,
    message,
)
from tests.fakes.actors import FakeVerifier, auth_headers
from tests.fakes.ai import DOWN, FakeCloud, FakeLocal, Gate, text_of
from tests.fakes.gemini import FAKE_KEY, FakeApiError, FakeGenaiClient, FakeModels
from tests.fakes.gemini import answer as gemini_answer
from tests.fakes.images import encoded, photo

QUESTIONS = "/ai/ownership-questions"
SEARCH = "/search/intent"
MATCHES = "/items/found1/matches"
SCAM = f"/chats/{chat().id}/scam-check"
INTENT = {"keywords": ["bag"], "type": "lost", "category": "bags", "color": "", "campusArea": ""}
RANKING = {"matches": [{"itemId": "lost1", "tier": "strong", "reason": "r", "differences": "d"}]}
SAFE_PHOTO = {
    "hasSensitiveData": False,
    "isIdOrBankCard": False,
    "detectedItems": [],
    "advice": "Looks fine.",
}
DESCRIPTION = {
    "title": "Blue bag",
    "category": "bags",
    "color": "blue",
    "description": "A blue bag.",
}


class Store:
    """The documents the routes can read."""

    def __init__(self) -> None:
        self.items: list[Item] = [found_item(), lost_item()]
        self.chat: Chat = chat()
        self.messages: list[ChatMessage] = [
            message(CLAIMANT.uid, "Pay me a deposit"),
            message(FINDER.uid, "my own words"),
        ]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    data = Store()

    def get(_self: object, item_id: str) -> Item | None:
        return next((item for item in data.items if item.id == item_id), None)

    def newest_active(_self: object, item_type: ItemType, limit: int) -> list[Item]:
        active = [i for i in data.items if i.type is item_type and i.status is ItemStatus.ACTIVE]
        return active[:limit]

    monkeypatch.setattr(ItemRepository, "get", get)
    monkeypatch.setattr(ItemRepository, "newest_active", newest_active)
    monkeypatch.setattr(
        ChatRepository, "get", lambda _self, cid: data.chat if cid == data.chat.id else None
    )
    monkeypatch.setattr(MessageRepository, "newest", lambda _self, _cid: list(data.messages))
    return data


class Api:
    def __init__(
        self, local: LocalProvider | None = None, cloud: CloudProvider | None = None
    ) -> None:
        settings = settings_for(Environment.PROD)
        no_client: Callable[[Any], Any] = lambda _settings: SimpleNamespace()  # noqa: E731
        self.app = create_app(
            settings,
            verifier=FakeVerifier([FINDER, CLAIMANT, ATTACKER]),
            services=ServiceContainer(
                settings, client_factory=no_client, ai_providers=AIProviders(local, cloud)
            ),
        )
        self.client = TestClient(self.app)

    def post(self, path: str, body: Any = None, actor: Actor | None = None) -> Response:
        headers = auth_headers(actor) if actor else {}
        response: Response = self.client.post("/api/v1" + path, json=body, headers=headers)
        return response


def code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


# --- Search intent ----------------------------------------------------------------------


def search(api: Api, query: str, **consent: Any) -> Response:
    return api.post(SEARCH, {"query": query, **consent})


def test_search_without_consent_stays_local() -> None:
    cloud = FakeCloud(INTENT)
    api = Api(FakeLocal(INTENT), cloud)
    body = search(api, "my blue bag").json()
    assert (body["keywords"], body["category"], body["type"]) == (["bag"], "bags", "lost")
    assert (body["source"], body["model"]) == ("LOCAL_SERVER", "fake-local")
    assert cloud.requests == []


@pytest.mark.parametrize(
    "query", ["black wallet", "tlefli lbortable black", "telephone noir black"]
)
@pytest.mark.parametrize("local", [None, FakeLocal(DOWN), FakeLocal("not json")])
def test_search_without_consent_falls_back_to_keywords_never_to_the_cloud(
    query: str, local: FakeLocal | None
) -> None:
    """Latin-script Darija gets the same protection as any other text."""
    cloud = FakeCloud(INTENT)
    body = search(Api(local, cloud), query).json()
    assert "black" in body["keywords"]
    assert (body["color"], body["source"], body["model"]) == ("black", None, None)
    assert cloud.requests == []


@pytest.mark.parametrize("consent", [{}, {"cloudConsent": False}])
def test_arabic_script_needs_consent(consent: dict[str, bool]) -> None:
    local, cloud = FakeLocal(INTENT), FakeCloud(INTENT)
    response = search(Api(local, cloud), "bag حقيبة", **consent)
    assert code(response) == (409, "consent_required")
    assert "حقيبة" not in response.text
    assert local.requests == cloud.requests == []


def test_search_with_consent_uses_the_cloud_then_keywords() -> None:
    local, cloud = FakeLocal(INTENT), FakeCloud(INTENT)
    api = Api(local, cloud)
    assert search(api, "حقيبة", cloudConsent=True).json()["source"] == "CLOUD_GEMINI"
    cloud.answer = DOWN
    body = search(api, "black bag", cloudConsent=True).json()
    assert (body["source"], body["keywords"]) == (None, ["black", "bag"])
    assert local.requests == []


def test_search_query_limits() -> None:
    api = Api()
    assert search(api, "x" * 300).status_code == 200
    for query in ("x" * 301, "", "  "):
        assert code(search(api, query)) == (422, "validation_failed")


# --- Ownership questions ------------------------------------------------------------------


def test_ownership_questions_are_local_with_static_templates_as_fallback() -> None:
    local, cloud = FakeLocal({"questions": ["What is inside?"]}), FakeCloud()
    api = Api(local, cloud)
    body = {"title": "Blue bag", "description": "Found in the library"}
    first = api.post(QUESTIONS, body, FINDER).json()
    assert (first["questions"], first["source"]) == (["What is inside?"], "LOCAL_SERVER")
    answers: list[Any] = [DOWN, {"questions": []}, "nonsense"]
    for answer in answers:
        local.answer = answer
        fallback = api.post(QUESTIONS, body, FINDER).json()
        assert fallback["questions"] == list(STATIC_QUESTION_TEMPLATES)
        assert fallback["source"] is None
    assert cloud.requests == []
    assert code(api.post(QUESTIONS, body)) == (401, "unauthenticated")


def test_a_secret_cannot_even_be_sent_to_ownership_questions() -> None:
    body = {"title": "Blue bag", "expectedDetails": "a green star"}
    assert code(Api().post(QUESTIONS, body, FINDER)) == (422, "validation_failed")


# --- Matches --------------------------------------------------------------------------------


def test_matches_are_public_and_prefer_the_cloud(store: Store) -> None:
    del store
    local, cloud = FakeLocal(RANKING), FakeCloud(RANKING)
    api = Api(local, cloud)
    for actor in (None, ATTACKER):
        body = api.post(MATCHES, actor=actor).json()
        assert [m["itemId"] for m in body["matches"]] == ["lost1"]
        assert body["source"] == "CLOUD_GEMINI"
    cloud.answer = DOWN
    assert api.post(MATCHES).json()["source"] == "LOCAL_SERVER"


@pytest.mark.parametrize("answer", [DOWN, "nonsense", {"matches": "none"}])
def test_matching_unavailable(store: Store, answer: Any) -> None:
    del store
    assert code(Api(FakeLocal(answer), FakeCloud(answer)).post(MATCHES)) == (
        503,
        "matching_unavailable",
    )
    assert code(Api().post(MATCHES)) == (503, "matching_unavailable")


def test_only_active_items_of_the_other_type_are_candidates(store: Store) -> None:
    store.items += [found_item("found2"), replace(lost_item("old"), status=ItemStatus.RETURNED)]
    cloud = FakeCloud(RANKING)
    Api(cloud=cloud).post(MATCHES)
    Api(cloud=cloud).post("/items/lost1/matches")
    from_found, from_lost = (request.parts[1].text for request in cloud.requests)  # type: ignore[union-attr]
    assert '"lost1"' in from_found
    assert "found2" not in from_found
    assert "old" not in from_found
    assert '"found1"' in from_lost
    assert '"found2"' in from_lost


def test_no_candidate_means_no_ai_call(store: Store) -> None:
    store.items = [found_item()]
    cloud = FakeCloud(RANKING)
    response = Api(cloud=cloud).post(MATCHES)
    assert (response.status_code, response.json()["matches"]) == (200, [])
    assert cloud.requests == []


def test_matches_for_a_missing_item_are_404(store: Store) -> None:
    del store
    assert code(Api(cloud=FakeCloud()).post("/items/nope/matches")) == (404, "not_found")


# --- Scam check -------------------------------------------------------------------------------


def test_scam_check_reads_only_the_other_persons_latest_messages(store: Store) -> None:
    store.messages = [message(CLAIMANT.uid, f"theirs {n}") for n in range(12)]
    store.messages.insert(6, message(FINDER.uid, "my own words"))
    local, cloud = FakeLocal({"isSuspicious": True, "reasons": ["Asks for money"]}), FakeCloud()
    body = Api(local, cloud).post(SCAM, actor=FINDER).json()
    assert (body["isSuspicious"], body["riskLevel"]) == (True, "warning")
    assert (body["reasons"], body["source"]) == (["Asks for money"], "LOCAL_SERVER")
    sent = text_of(local.requests[0])
    assert [n for n in range(12) if f'"theirs {n}"' in sent] == list(range(2, 12))
    for private in ("my own words", FINDER.uid, CLAIMANT.uid, "Mouad", store.chat.item_title):
        assert private not in sent
    assert cloud.requests == []


@pytest.mark.parametrize("answer", [DOWN, "nonsense", {"reasons": []}, {"isSuspicious": "no"}])
def test_an_unchecked_chat_is_never_called_safe(store: Store, answer: Any) -> None:
    del store
    body = Api(FakeLocal(answer), FakeCloud()).post(SCAM, actor=FINDER).json()
    assert (body["riskLevel"], body["source"], body["isSuspicious"]) == (None, None, False)
    assert body["advice"] == STATIC_CHAT_SAFETY_TIPS[0]


def test_no_message_from_the_other_person_means_no_ai_call(store: Store) -> None:
    store.messages = [message(FINDER.uid, "hello?")]
    local = FakeLocal()
    body = Api(local).post(SCAM, actor=FINDER).json()
    assert (body["riskLevel"], local.requests) == (None, [])


def test_scam_check_is_for_participants_only(store: Store) -> None:
    del store
    local = FakeLocal()
    api = Api(local)
    assert code(api.post(SCAM)) == (401, "unauthenticated")
    assert code(api.post(SCAM, actor=ATTACKER)) == (404, "not_found")
    assert code(api.post("/chats/none/scam-check", actor=FINDER)) == (404, "not_found")
    assert local.requests == []


# --- Photos -------------------------------------------------------------------------------------


def check_photo(api: Api, data: bytes) -> Any:
    files = {"photo": ("a.jpg", data)}
    return api.client.post("/api/v1/photos/check", files=files, headers=auth_headers(FINDER)).json()


def redact(api: Api, data: bytes, token: str) -> Response:
    form = {"checkToken": token, "regions": "[]", "reviewed": "true"}
    response: Response = api.client.post(
        "/api/v1/photos/redact",
        files={"photo": ("a.jpg", data)},
        data=form,
        headers=auth_headers(FINDER),
    )
    return response


@pytest.mark.parametrize(
    ("changes", "result", "redacted"),
    [
        ({}, "ok", 200),
        ({"hasSensitiveData": True, "detectedItems": ["face"]}, "sensitive", 200),
        ({"detectedItems": ["phone number"]}, "sensitive", 200),
        ({"isIdOrBankCard": True}, "id_or_card", 422),
        ({"isIdOrBankCard": True, "hasSensitiveData": True}, "id_or_card", 422),
    ],
)
def test_photo_check_results(changes: dict[str, Any], result: str, redacted: int) -> None:
    cloud = FakeCloud()
    api = Api(FakeLocal({**SAFE_PHOTO, **changes}), cloud)
    data = encoded(photo())
    body = check_photo(api, data)
    assert (body["result"], body["source"], body["model"]) == (result, "LOCAL_SERVER", "fake-local")
    assert body["detectedItems"] == changes.get("detectedItems", [])
    assert ("cannot be posted" in body["advice"]) is (result == "id_or_card")
    response = redact(api, data, body["checkToken"])
    assert response.status_code == redacted
    if redacted == 422:
        assert response.json()["code"] == "id_or_card_blocked"
    assert cloud.requests == []


INCOMPLETE = [
    {key: value for key, value in SAFE_PHOTO.items() if key != missing} for missing in SAFE_PHOTO
]


@pytest.mark.parametrize(
    "answer",
    [
        DOWN,
        "",
        "The photo is safe.",
        "{}",
        {**SAFE_PHOTO, "hasSensitiveData": "false"},
        *INCOMPLETE,
    ],
)
def test_an_incomplete_photo_check_is_unavailable_and_needs_a_review(answer: Any) -> None:
    cloud = FakeCloud(SAFE_PHOTO)
    body = check_photo(Api(FakeLocal(answer), cloud), encoded(photo()))
    assert (body["result"], body["source"], body["detectedItems"]) == ("unavailable", None, [])
    assert "review the photo" in body["advice"]
    assert cloud.requests == []


def test_the_ai_gets_the_small_clean_image_not_the_upload() -> None:
    local = FakeLocal(SAFE_PHOTO)
    data = encoded(photo(1280, 960), comment=b"SecretNote")
    check_photo(Api(local), data)
    (part,) = local.requests[0].parts
    assert isinstance(part, ImagePart)
    assert b"SecretNote" in data
    assert b"SecretNote" not in part.jpeg
    assert part.jpeg != data


def test_a_waiting_ai_call_does_not_hold_an_image_job() -> None:
    gate = Gate()
    api = Api(FakeLocal(gate))
    data = encoded(photo())
    threads = [
        threading.Thread(target=check_photo, args=(api, data), daemon=True) for _ in range(3)
    ]
    with api.client:  # one event loop for all requests, as on the real server
        for thread in threads:
            thread.start()
        # A third AI call starts although only two image jobs may run.
        started = [gate.started.acquire(timeout=10) for _ in threads]
        gate.open.set()
        for thread in threads:
            thread.join(10)
    assert started == [True] * 3


def test_the_fifth_ai_call_at_once_uses_the_fallback() -> None:
    gate = Gate()
    api = Api(FakeLocal(gate))
    body = {"title": "Blue bag"}
    results: list[Response] = []
    threads = [
        threading.Thread(target=lambda: results.append(api.post(QUESTIONS, body, FINDER)))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for _ in threads:
        assert gate.started.acquire(timeout=10)
    fifth = api.post(QUESTIONS, body, CLAIMANT).json()
    assert fifth["questions"] == list(STATIC_QUESTION_TEMPLATES)
    photo_body = check_photo(api, encoded(photo()))
    assert photo_body["result"] == "unavailable"
    gate.open.set()
    for thread in threads:
        thread.join(10)
    assert [r.status_code for r in results] == [200] * 4


def approved(api: Api) -> dict[str, str]:
    data = encoded(photo())
    response = redact(api, data, check_photo(api, data)["checkToken"])
    assert response.status_code == 200
    body: dict[str, str] = response.json()
    return body


def test_describe_accepts_only_the_callers_approved_thumbnail() -> None:
    local, cloud = FakeLocal(DOWN), FakeCloud(DESCRIPTION)
    api = Api(local, cloud)
    good = approved(api)
    body = api.post("/photos/describe", good, FINDER).json()
    assert (body["title"], body["category"], body["source"]) == ("Blue bag", "bags", "CLOUD_GEMINI")
    (part,) = cloud.requests[0].parts
    assert isinstance(part, ImagePart)
    assert part.jpeg.startswith(b"\xff\xd8")
    other = {**good, "thumbnailDataUrl": THUMBNAIL_PREFIX + "/9j/AAAA"}
    for wrong, actor in (
        (good, CLAIMANT),
        (other, FINDER),
        ({**good, "approvalToken": "x"}, FINDER),
    ):
        refused = api.post("/photos/describe", wrong, actor)
        assert code(refused) == (422, "thumbnail_not_approved")
    assert code(api.post("/photos/describe", good)) == (401, "unauthenticated")
    assert len(cloud.requests) == 1


def test_describe_without_an_answer_is_an_error_the_user_can_work_around() -> None:
    api = Api()
    assert code(api.post("/photos/describe", approved(api), FINDER)) == (
        503,
        "temporarily_unavailable",
    )


def test_describe_body_limit() -> None:
    api = Api()
    big = {"thumbnailDataUrl": THUMBNAIL_PREFIX + "A" * 349_900, "approvalToken": "x"}
    assert code(api.post("/photos/describe", big, FINDER)) == (422, "thumbnail_not_approved")
    big["approvalToken"] = "x" * 200_000
    assert code(api.post("/photos/describe", big, FINDER)) == (413, "payload_too_large")


# --- All together ---------------------------------------------------------------------------------


def test_all_ai_endpoints_share_one_limit_per_user(store: Store) -> None:
    del store
    api = Api()
    calls: list[tuple[str, Any]] = [
        (SEARCH, {"query": "bag"}),
        (QUESTIONS, {"title": "Blue bag"}),
        (SCAM, None),
        (MATCHES, None),
        ("/photos/describe", {}),
    ]
    statuses = [api.post(path, body, FINDER).status_code for path, body in calls * 2]
    assert len(statuses) == USER_LIMIT
    assert 429 not in statuses
    for path, body in calls:
        response = api.post(path, body, FINDER)
        assert code(response) == (429, "rate_limited")
        assert int(response.headers["retry-after"]) > 0
    files = {"photo": ("a.jpg", encoded(photo()))}
    photo_check = api.client.post("/api/v1/photos/check", files=files, headers=auth_headers(FINDER))
    assert code(photo_check) == (429, "rate_limited")
    assert api.post(SEARCH, {"query": "bag"}).status_code == 200  # signed out: another limit


def test_logs_hold_no_user_content(store: Store, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    marker = "log-marker"
    store.messages = [message(CLAIMANT.uid, marker)]
    store.items = [replace(item, title=marker) for item in store.items]

    def explode(request: AIRequest) -> str:
        raise RuntimeError(text_of(request))

    api = Api(FakeLocal(explode), FakeCloud(explode))
    api.post(SEARCH, {"query": marker})
    api.post(SEARCH, {"query": marker, "cloudConsent": True})
    api.post(QUESTIONS, {"title": marker}, FINDER)
    api.post(SCAM, actor=FINDER)
    assert code(api.post(MATCHES)) == (503, "matching_unavailable")
    api.post(SEARCH, {"query": marker + " حقيبة"})
    assert "ai task match_rank: CLOUD_GEMINI failed (RuntimeError)" in caplog.text
    assert marker not in caplog.text


def test_responses_are_plain_json_of_the_contract(store: Store) -> None:
    del store
    raw = Api(cloud=FakeCloud(RANKING)).post(MATCHES).text
    assert set(json.loads(raw)) == {"source", "model", "latencyMs", "matches"}


# --- Gemini built by the app from its settings (Phase 8.6) ------------------------------------


class GeminiApp:
    """The real container builds GeminiProvider; ``google.genai`` is a fake module."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, *, key: str | None = FAKE_KEY, sdk: bool = True
    ) -> None:
        self.models = FakeModels()
        self.clients: list[dict[str, Any]] = []

        def client(**kwargs: Any) -> FakeGenaiClient:
            self.clients.append(kwargs)
            return FakeGenaiClient(self.models)

        module = ModuleType(gemini_module.SDK_MODULE)
        module.Client = client  # type: ignore[attr-defined]
        module.DebugConfig = dict  # type: ignore[attr-defined]
        # None makes the import fail, as when the SDK is not installed.
        monkeypatch.setitem(sys.modules, gemini_module.SDK_MODULE, module if sdk else None)
        settings = settings_for(Environment.PROD).model_copy(
            update={"gemini_api_key": SecretStr(key) if key is not None else None}
        )
        no_client: Callable[[Any], Any] = lambda _settings: SimpleNamespace()  # noqa: E731
        app = create_app(
            settings,
            verifier=FakeVerifier([FINDER, CLAIMANT, ATTACKER]),
            services=ServiceContainer(settings, client_factory=no_client),
        )
        self.client = TestClient(app)

    def post(self, path: str, actor: Actor | None = None) -> Response:
        headers = auth_headers(actor) if actor else {}
        response: Response = self.client.post("/api/v1" + path, headers=headers)
        return response


def test_m0_matching_uses_gemini_built_from_the_settings(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store
    app = GeminiApp(monkeypatch)
    app.models.reply = gemini_answer(RANKING)
    response = app.post(MATCHES)
    body = response.json()
    assert [m["itemId"] for m in body["matches"]] == ["lost1"]
    assert (body["source"], body["model"]) == ("CLOUD_GEMINI", GEMINI_MODEL_DEFAULT)
    [options] = app.clients
    assert options.pop("debug_config") == {
        "client_mode": None,
        "replays_directory": None,
        "replay_id": None,
    }
    assert options == gemini_module.client_options(FAKE_KEY, 25.0)
    assert FAKE_KEY not in response.text
    [call] = app.models.calls
    assert call["config"]["system_instruction"] == match_rank.INSTRUCTIONS
    sent = str(call["contents"])
    for private in (*found_item().questions, FINDER.uid, CLAIMANT.uid, "Mouad", "Amine"):
        assert private not in sent


@pytest.mark.parametrize(
    "reply", [FakeApiError(429), FakeApiError(503), gemini_answer("nonsense"), TimeoutError()]
)
def test_m0_matching_without_a_usable_gemini_reply_is_unavailable(
    store: Store, monkeypatch: pytest.MonkeyPatch, reply: Any, caplog: pytest.LogCaptureFixture
) -> None:
    del store
    app = GeminiApp(monkeypatch)
    app.models.reply = reply
    response = app.post(MATCHES)
    assert code(response) == (503, "matching_unavailable")
    assert FAKE_KEY not in response.text + caplog.text


def test_no_key_means_no_gemini(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    del store
    app = GeminiApp(monkeypatch, key=None)
    assert code(app.post(MATCHES)) == (503, "matching_unavailable")
    assert (app.clients, app.models.calls) == ([], [])


def test_without_the_sdk_the_app_starts_with_cloud_ai_off(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store
    app = GeminiApp(monkeypatch, sdk=False)
    assert code(app.post(MATCHES)) == (503, "matching_unavailable")
    assert (app.clients, app.models.calls) == ([], [])


def test_local_only_tasks_never_reach_a_configured_gemini(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    del store
    app = GeminiApp(monkeypatch)
    app.models.reply = gemini_answer({"isSuspicious": True, "reasons": ["x"]})
    body = app.post(SCAM, actor=FINDER).json()
    assert (body["riskLevel"], body["source"]) == (None, None)  # static tips, no AI
    assert app.models.calls == []
