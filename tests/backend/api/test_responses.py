"""Idempotent results become HTTP responses with the right status and replay header."""

from findback_backend.api.responses import REPLAYED_HEADER, idempotent_response
from findback_backend.services.idempotency import Idempotent
from findback_contracts.common import CreatedResponse


def test_new_result_has_its_status_and_no_replay_header() -> None:
    response = idempotent_response(Idempotent(CreatedResponse(id="a"), 201))
    assert response.status_code == 201
    assert response.body == b'{"id":"a"}'
    assert REPLAYED_HEADER.lower() not in response.headers


def test_replayed_result_is_marked() -> None:
    response = idempotent_response(Idempotent(CreatedResponse(id="a"), 201, replayed=True))
    assert response.status_code == 201
    assert response.headers[REPLAYED_HEADER] == "true"
