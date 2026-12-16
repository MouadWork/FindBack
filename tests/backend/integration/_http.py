"""Helpers for the HTTP tests: request bodies and calls the Streamlit client would make."""

import uuid
from typing import Any

from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2

from findback_backend.api.registry import API_PREFIX
from findback_backend.domain.actor import Actor
from tests.fakes.actors import auth_headers

ITEM: dict[str, Any] = {
    "type": "found",
    "title": "Black Wireless Earbuds Case",
    "category": "electronics",
    "color": "black",
    "description": "Found near the main science library steps.",
    "campusArea": "Science Library",
    "date": "2026-11-28",
    "questions": ["What sticker is inside the lid?"],
    "expectedDetails": "Has a green star sticker inside.",
}
ANSWERS = {"answers": ["Green star sticker"]}


def new_key() -> str:
    return str(uuid.uuid4())


def url(path: str) -> str:
    return API_PREFIX + path


def call(
    api: TestClient,
    method: str,
    path: str,
    actor: Actor | None = None,
    *,
    json: Any = None,
    key: str | None = None,
    params: Any = None,
) -> Response:
    headers = auth_headers(actor, key) if actor is not None else {}
    response: Response = api.request(method, url(path), json=json, headers=headers, params=params)
    return response


def post_item(api: TestClient, actor: Actor, **changes: Any) -> str:
    response = call(api, "POST", "/items", actor, json={**ITEM, **changes}, key=new_key())
    assert response.status_code == 201, response.text
    item_id: str = response.json()["id"]
    return item_id


def claim(api: TestClient, actor: Actor, item_id: str) -> str:
    response = call(api, "POST", f"/items/{item_id}/claims", actor, json=ANSWERS, key=new_key())
    assert response.status_code == 201, response.text
    claim_id: str = response.json()["id"]
    return claim_id


def decide(api: TestClient, actor: Actor, claim_id: str, decision: str) -> Response:
    return call(
        api,
        "POST",
        f"/claims/{claim_id}/decision",
        actor,
        json={"decision": decision},
        key=new_key(),
    )


def send(api: TestClient, actor: Actor, chat_id: str, text: str) -> Response:
    return call(
        api, "POST", f"/chats/{chat_id}/messages", actor, json={"text": text}, key=new_key()
    )


def code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]
