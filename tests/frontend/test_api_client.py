"""The typed API client, against a mocked transport (no network)."""

import json

import httpx
import pytest

from findback_contracts.enums import ItemCategory, ItemType, PhotoCheckResult
from findback_contracts.items import ItemCreateRequest
from findback_contracts.photos import Region
from findback_contracts.search import ItemSearchFilters
from findback_frontend.api_client import (
    BAD_RESPONSE,
    MAX_TOKEN_LENGTH,
    UNREACHABLE,
    ApiError,
    FindBackApi,
    usable_token,
)
from tests.frontend.fake_backend import API, FakeBackend, error, item


def test_every_call_identifies_the_app_and_sends_the_session_as_bearer() -> None:
    backend = FakeBackend()
    with backend.client("session-1") as api:
        assert api.signed_in
        assert api.me().display_name == "Prof Demo"
    sent = backend.last("GET", "/me")
    assert sent.headers["x-findback-client"] == "streamlit"
    assert sent.headers["authorization"] == "Bearer session-1"
    assert "cookie" not in sent.headers


def test_a_guest_sends_no_authorization_header() -> None:
    backend = FakeBackend(items=[item("a")])
    with backend.client(None) as api:
        assert not api.signed_in
        assert [entry.id for entry in api.list_items(ItemSearchFilters())] == ["a"]
    assert "authorization" not in backend.last("GET", "/items").headers


@pytest.mark.parametrize(
    "token",
    ["", "with space", "new\nline", "é" * 4, "x" * (MAX_TOKEN_LENGTH + 1)],
)
def test_a_token_that_could_break_the_header_is_never_sent(token: str) -> None:
    assert usable_token(token) is None
    assert not FindBackApi(API, token).signed_in


def test_usable_token_keeps_a_normal_token() -> None:
    assert usable_token("abc.DEF-123_x") == "abc.DEF-123_x"


def test_filters_become_camel_case_query_parameters_without_defaults() -> None:
    backend = FakeBackend()
    filters = ItemSearchFilters(
        query_text="red", type=ItemType.FOUND, category=ItemCategory.KEYS, campus_area="Lib"
    )
    with backend.client() as api:
        api.list_items(filters)
        api.list_items(ItemSearchFilters(status="all"))
    first, second = [r.url.params for r in backend.requests]
    assert dict(first) == {
        "queryText": "red",
        "type": "found",
        "category": "keys",
        "campusArea": "Lib",
    }
    assert dict(second) == {"status": "all"}


def test_item_ids_are_escaped_in_the_path() -> None:
    backend = FakeBackend()
    with backend.client() as api, pytest.raises(ApiError):
        api.get_item("../me")
    assert backend.requests[-1].url.raw_path == b"/api/v1/items/..%2Fme"


def test_create_item_sends_the_contract_body_and_the_idempotency_key() -> None:
    backend = FakeBackend()
    request = ItemCreateRequest.model_validate(
        {
            "type": "found",
            "title": "Red keys",
            "category": "keys",
            "color": "Red",
            "description": "Three keys.",
            "campusArea": "Library",
            "date": "2026-12-14",
        }
    )
    with backend.client("s") as api:
        assert api.create_item(request, "key-12345678901234") == "new0"
    sent = backend.last("POST", "/items")
    assert sent.headers["idempotency-key"] == "key-12345678901234"
    body = json.loads(sent.content)
    assert body["campusArea"] == "Library"
    assert "thumbnailDataUrl" not in body


def test_photo_check_and_redact_use_the_multipart_fields_of_the_backend() -> None:
    backend = FakeBackend(regions=[{"x": 1, "y": 2, "width": 3, "height": 4}])
    with backend.client("s") as api:
        check = api.check_photo(b"jpeg-bytes", "p.jpg", "image/jpeg")
        assert check.result is PhotoCheckResult.UNAVAILABLE
        result = api.redact_photo(
            b"jpeg-bytes", "p.jpg", "image/jpeg", check.check_token, check.suggested_regions
        )
    assert result.approval_token == "ok-1"  # noqa: S105 (a fake token)
    redact = backend.last("POST", "/photos/redact")
    content = redact.content.decode("latin-1")
    assert 'name="checkToken"' in content
    assert "check-1" in content
    assert 'name="reviewed"' in content
    assert "true" in content
    assert '[{"x": 1, "y": 2, "width": 3, "height": 4}]' in content
    assert 'name="photo"; filename="p.jpg"' in content


def test_redact_without_regions_sends_an_empty_list() -> None:
    backend = FakeBackend()
    regions: list[Region] = []
    with backend.client("s") as api:
        api.redact_photo(b"x", "p.png", "image/png", "t", regions)
    assert '"regions"\r\n\r\n[]' in backend.last("POST", "/photos/redact").content.decode()


def test_other_calls_return_their_contract_models() -> None:
    backend = FakeBackend(items=[item("a")], matches={"matches": [{"itemId": "b"}]})
    with backend.client("s") as api:
        assert api.healthy()
        assert api.get_item("a").title == "Item a"
        assert api.rank_matches("a").matches[0].item_id == "b"
        assert api.search_intent("red keys").keywords == ["red"]
        assert [entry.id for entry in api.my_items()] == ["a"]
        assert api.logout() == "ticket-1"
    assert json.loads(backend.last("POST", "/search/intent").content) == {
        "query": "red keys",
        "cloudConsent": False,
    }
    assert json.loads(backend.last("POST", "/items/a/matches").content) == {"cloudConsent": False}


def test_backend_errors_keep_their_code_and_message() -> None:
    backend = FakeBackend(fail={"GET /items": error(429, "rate_limited", "Slow down.")})
    with backend.client() as api, pytest.raises(ApiError) as raised:
        api.list_items(ItemSearchFilters())
    assert (raised.value.status, raised.value.code, raised.value.message) == (
        429,
        "rate_limited",
        "Slow down.",
    )


def test_an_error_without_a_json_body_gets_a_generic_code() -> None:
    backend = FakeBackend(fail={"GET /me": httpx.Response(502, text="<html>bad gateway</html>")})
    with backend.client("s") as api, pytest.raises(ApiError) as raised:
        api.me()
    assert (raised.value.code, raised.value.message) == ("http_502", "")


def test_an_unreachable_backend_is_one_clear_error() -> None:
    backend = FakeBackend(down=True)
    with backend.client() as api:
        assert not api.healthy()
        with pytest.raises(ApiError) as raised:
            api.list_items(ItemSearchFilters())
    assert raised.value.code == UNREACHABLE


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"items": "not a list"}),
    ],
)
def test_an_answer_that_does_not_fit_the_contract_is_refused(reply: httpx.Response) -> None:
    backend = FakeBackend(fail={"GET /items": reply})
    with backend.client() as api, pytest.raises(ApiError) as raised:
        api.list_items(ItemSearchFilters())
    assert raised.value.code == BAD_RESPONSE


def test_redirects_are_never_followed() -> None:
    backend = FakeBackend(
        fail={"GET /me": httpx.Response(303, headers={"location": "http://elsewhere.test/"})}
    )
    with backend.client("s") as api, pytest.raises(ApiError) as raised:
        api.me()
    assert raised.value.status == 303
    assert len(backend.requests) == 1
