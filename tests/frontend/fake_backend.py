"""An in-memory stand-in for the FindBack API, served through ``httpx.MockTransport``.

It only answers the routes the frontend calls, in the shapes of the shared contracts.
Every request is recorded so tests can check headers and bodies.
"""

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from findback_backend.ai.tasks.search_intent import has_arabic_script
from findback_contracts.items import ItemPublic
from findback_frontend.api_client import FindBackApi
from findback_frontend.config import FrontendConfig

API = "http://api.test"
PREFIX = "/api/v1"
THUMB = "data:image/jpeg;base64,/9j/AAAA"


def item(item_id: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": item_id,
        "ownerName": "Sara",
        "type": "lost",
        "title": f"Item {item_id}",
        "category": "keys",
        "color": "Red",
        "description": "A short description.",
        "campusArea": "Library",
        "date": "2026-12-10",
        "status": "active",
        "questions": [],
        "createdAt": 1_765_000_000_000,
    }
    return base | fields


def claim(claim_id: str, item_id: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": claim_id,
        "itemId": item_id,
        "itemTitle": f"Item {item_id}",
        "claimantName": "Omar",
        "answers": [],
        "status": "pending",
        "createdAt": 1_765_100_000_000,
    }
    return base | fields


def chat(chat_id: str, **fields: Any) -> dict[str, Any]:
    """A chat between the signed-in user ``u1`` (finder by default) and ``u2``."""
    base: dict[str, Any] = {
        "id": chat_id,
        "claimId": chat_id,
        "itemId": chat_id.split("_")[0],
        "itemTitle": f"Item {chat_id}",
        "participants": ["u1", "u2"],
        "finderUid": "u1",
        "claimantUid": "u2",
        "status": "open",
        "blockedBy": None,
        "createdAt": 1_765_200_000_000,
        "updatedAt": 1_765_200_000_000,
    }
    return base | fields


def message(message_id: str, sender: str, text: str, at: int = 1_765_200_000_000) -> dict[str, Any]:
    return {"id": message_id, "senderUid": sender, "text": text, "createdAt": at}


def note(note_id: str, kind: str, ref_id: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": note_id,
        "type": kind,
        "refType": "claim" if kind.startswith("claim_") else "chat",
        "refId": ref_id,
        "itemTitle": "Red keys",
        "createdAt": 1_765_400_000_000,
        "updatedAt": 1_765_400_000_000,
        "read": False,
    }
    return base | fields


def auth_links(at: Any) -> list[str]:
    """The same-tab sign-in and sign-out links (``components.auth_link``) on a page."""
    return [str(e.proto) for e in at.get("html") if 'class="fb-authlink' in e.proto.body]


def published(at: Any) -> bool:
    """Whether the report page shows its success card."""
    return any("Your report is published" in e.proto.body for e in at.get("html"))


def error(status: int, code: str, message: str = "Refused.") -> httpx.Response:
    return httpx.Response(status, json={"code": code, "message": message, "requestId": "r1"})


@dataclass
class FakeBackend:
    items: list[dict[str, Any]] = field(default_factory=list)
    user: str | None = "Prof Demo"  # display name for a valid session; None = refused
    matches: dict[str, Any] | httpx.Response | None = None
    simple_matches: dict[str, Any] | httpx.Response | None = None
    photo_result: str = "unavailable"
    regions: list[dict[str, int]] = field(default_factory=list)
    detection: dict[str, Any] | None = None  # ``/photos/check`` detection; None: left out
    fail: dict[str, httpx.Response] = field(default_factory=dict)  # "METHOD /path" -> reply
    down: bool = False
    mine: list[str] | None = None  # ids returned by /me/items; None = every item
    my_claims: list[dict[str, Any]] = field(default_factory=list)
    received: list[dict[str, Any]] = field(default_factory=list)
    secrets: dict[str, str] = field(default_factory=dict)
    chats: list[dict[str, Any]] = field(default_factory=list)
    messages: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    page_size: int = 200  # messages per page, like MESSAGES_PAGE_MAX
    truncate_next_poll: bool = False  # answer the next ``after`` poll with overlapTruncated
    scam: dict[str, Any] = field(default_factory=lambda: {"advice": "Meet in a public place."})
    reports: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    # The server's answer without a local AI: static templates and no source.
    suggestions: dict[str, Any] = field(
        default_factory=lambda: {
            "questions": [
                "What sticker, scratch, or unique mark is on the item?",
                "What exact item or note was inside it?",
            ],
            "source": None,
        }
    )
    # A dev/test server's diagnostics; None: the route does not exist (production).
    diagnostics: dict[str, Any] | None = field(
        default_factory=lambda: {
            "backend": "ok",
            "firestore": "reachable",
            "localAi": "off",
            "cloudAi": "off",
            "detection": "unavailable",
        }
    )
    # ``POST /search/intent`` (public): what the server read from the query.
    intent: dict[str, Any] = field(
        default_factory=lambda: {"keywords": ["red"], "category": "keys"}
    )
    # ``POST /photos/describe``: the suggestion for an approved thumbnail.
    described: dict[str, Any] = field(
        default_factory=lambda: {
            "title": "Blue water bottle",
            "category": "accessories",
            "color": "Blue",
            "description": "A blue metal bottle with a dent.",
            "source": "LOCAL_SERVER",
        }
    )
    # ``GET /ai/features``; None: the server does not say, so pages ask for each request.
    ai: dict[str, bool] | None = None
    deleted_account: bool = False  # set by ``POST /me/delete``
    requests: list[httpx.Request] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down", request=request)
        path = request.url.path.removeprefix(PREFIX)
        key = f"{request.method} {path}"
        if key in self.fail:
            return self.fail[key]
        signed_in = request.headers.get("authorization", "").startswith("Bearer ")
        if key == "GET /health":
            return httpx.Response(200, json={"status": "ok"})
        if key == "GET /ai/features" and self.ai is not None:
            return httpx.Response(200, json=self.ai)
        if key == "GET /items":
            return httpx.Response(200, json={"items": self._filtered(request.url.params)})
        if request.method == "GET" and path.startswith("/items/") and path.count("/") == 2:
            found = [entry for entry in self.items if entry["id"] == path.split("/")[2]]
            return httpx.Response(200, json=found[0]) if found else error(404, "not_found")
        if key == "POST /search/intent":
            return self._intent(request)
        if key.startswith("GET /items/") and path.endswith("/matches/simple"):
            if isinstance(self.simple_matches, httpx.Response):
                return self.simple_matches
            return httpx.Response(200, json=self.simple_matches or {"matches": []})
        if request.method == "POST" and path.endswith("/matches"):
            if isinstance(self.matches, httpx.Response):
                return self.matches
            return httpx.Response(200, json=self.matches or {"matches": []})
        if not signed_in or self.user is None:
            return error(401, "unauthenticated", "Sign in first.")
        return self._signed_in(key, request)

    def _signed_in(self, key: str, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix(PREFIX)
        if key == "GET /me":
            return httpx.Response(200, json={"uid": "u1", "displayName": self.user})
        if key == "POST /items":
            body = json.loads(request.content)
            new = item(f"new{len(self.items)}", **body, ownerName=self.user)
            self.items.insert(0, new)
            return httpx.Response(201, json={"id": new["id"]})
        if key == "POST /photos/check":
            return httpx.Response(
                200,
                json={
                    "result": self.photo_result,
                    "checkToken": "check-1",
                    "width": 640,
                    "height": 480,
                    "suggestedRegions": self.regions,
                }
                | ({} if self.detection is None else {"detection": self.detection}),
            )
        if key == "POST /photos/redact":
            return httpx.Response(200, json={"thumbnailDataUrl": THUMB, "approvalToken": "ok-1"})
        if key == "POST /auth/logout":
            return httpx.Response(200, json={"ticket": "ticket-1"})
        if key == "GET /me/export":
            return httpx.Response(
                200,
                json={
                    "exportedAt": 1_765_200_000_000,
                    "profile": {"uid": "u1", "displayName": self.user},
                    "items": [e for e in self.items if self.mine is None or e["id"] in self.mine],
                    "claimsMade": self.my_claims,
                },
            )
        if key == "POST /me/delete":
            if json.loads(request.content) != {"confirmation": "DELETE"}:
                return error(422, "invalid_request")
            self.deleted_account = True
            return httpx.Response(200, json={"ticket": "ticket-del", "itemsDeleted": 2})
        if key == "GET /me/items":
            own = [e for e in self.items if self.mine is None or e["id"] in self.mine]
            return httpx.Response(200, json={"items": own})
        if key.startswith(("PUT /items/", "DELETE /items/", "GET /items/")):
            return self._own_item(request, path)
        if key == "GET /claims":
            role = request.url.params.get("role")
            claims = self.received if role == "finder" else self.my_claims
            return httpx.Response(200, json={"claims": claims})
        if request.method == "POST" and path.startswith("/items/") and path.endswith("/claims"):
            return self._new_claim(request, path.split("/")[2])
        if request.method == "POST" and path.endswith("/decision"):
            return self._decide(request, path.split("/")[2])
        if path.startswith("/notifications"):
            return self._notifications(request, path)
        if path.startswith("/chats"):
            return self._chat_route(request, path)
        if key == "POST /reports":
            if not request.headers.get("idempotency-key"):
                return error(400, "idempotency_key_required")
            self.reports.append(json.loads(request.content))
            return httpx.Response(201, json={"id": f"r{len(self.reports)}"})
        if key == "GET /diagnostics":
            if self.diagnostics is None:
                return httpx.Response(404, json={"code": "not_found", "message": "Not found."})
            return httpx.Response(200, json=self.diagnostics)
        if key == "POST /ai/ownership-questions":
            return httpx.Response(200, json=self.suggestions)
        if key == "POST /photos/describe":
            body = json.loads(request.content)
            if (body["thumbnailDataUrl"], body["approvalToken"]) != (THUMB, "ok-1"):
                return error(422, "thumbnail_not_approved")
            return httpx.Response(200, json=self.described)
        return error(404, "not_found")

    def _intent(self, request: httpx.Request) -> httpx.Response:
        """The server's consent rule: Arabic script needs the user's cloud consent."""
        body = json.loads(request.content)
        if has_arabic_script(body["query"]) and not body["cloudConsent"]:
            return error(409, "consent_required", "Consent is required.")
        return httpx.Response(200, json=self.intent)

    def _notifications(self, request: httpx.Request, path: str) -> httpx.Response:
        unread = [n for n in self.notes if not n["read"]]
        if path == "/notifications":
            return httpx.Response(200, json={"notifications": self.notes})
        if path == "/notifications/unread-count":
            return httpx.Response(200, json={"count": len(unread)})
        if path == "/notifications/read-all" and request.method == "POST":
            for entry in unread:
                entry["read"] = True
            return httpx.Response(200, json={"count": 0})
        found = [n for n in self.notes if f"/notifications/{n['id']}/read" == path]
        if not found or request.method != "POST":
            return error(404, "not_found")
        found[0]["read"] = True
        return httpx.Response(200, json=found[0])

    def _chat_route(self, request: httpx.Request, path: str) -> httpx.Response:
        parts = path.split("/")
        if path == "/chats":
            return httpx.Response(200, json={"chats": self.chats})
        found = [entry for entry in self.chats if entry["id"] == parts[2]]
        if not found:
            return error(404, "not_found")
        current = found[0]
        action = parts[3] if len(parts) > 3 else ""
        if request.method == "GET" and not action:
            return httpx.Response(200, json=current)
        if action == "messages" and request.method == "GET":
            return self._page(current["id"], request.url.params.get("after"))
        if action == "scam-check":
            return httpx.Response(200, json=self.scam)
        if not request.headers.get("idempotency-key"):
            return error(400, "idempotency_key_required")
        if current["status"] != "open":
            return error(409, "invalid_state")
        if action == "messages":
            thread = self.messages.setdefault(current["id"], [])
            text = json.loads(request.content)["text"]
            new = message(f"m{len(thread) + 1}", "u1", text, 1_765_300_000_000 + len(thread))
            thread.append(new)
            return httpx.Response(201, json=new)
        if action == "block":
            current.update(status="blocked", blockedBy="u1")
        else:  # return
            current["status"] = "closed"
        return httpx.Response(200, json=current)

    def _page(self, chat_id: str, after: str | None) -> httpx.Response:
        """Cursor ``"<n>"``: the index after the last message examined."""
        thread = self.messages.get(chat_id, [])
        if after is not None and self.truncate_next_poll:
            self.truncate_next_poll = False
            return httpx.Response(200, json={"messages": [], "nextCursor": after,
                                             "overlapTruncated": True})  # fmt: skip
        start = int(after) if after is not None else 0
        page = thread[start : start + self.page_size]
        cursor = str(start + len(page)) if thread or after is not None else None
        return httpx.Response(200, json={"messages": page, "nextCursor": cursor})

    def _own_item(self, request: httpx.Request, path: str) -> httpx.Response:
        item_id = path.split("/")[2]
        found = [entry for entry in self.items if entry["id"] == item_id]
        if not found:
            return error(404, "not_found")
        if path.endswith("/secret"):
            if request.method == "PUT":
                self.secrets[item_id] = json.loads(request.content)["expectedDetails"]
            details = self.secrets.get(item_id, "")
            return httpx.Response(200, json={"itemId": item_id, "expectedDetails": details})
        if request.method == "DELETE":
            self.items.remove(found[0])
            return httpx.Response(204)
        found[0].update(json.loads(request.content))
        return httpx.Response(200, json=found[0])

    def _new_claim(self, request: httpx.Request, item_id: str) -> httpx.Response:
        if not request.headers.get("idempotency-key"):
            return error(400, "idempotency_key_required")
        answers = json.loads(request.content)["answers"]
        new = claim(f"{item_id}_u1", item_id, answers=answers, claimantName=self.user)
        self.my_claims.append(new)
        return httpx.Response(201, json={"id": new["id"]})

    def _decide(self, request: httpx.Request, claim_id: str) -> httpx.Response:
        if not request.headers.get("idempotency-key"):
            return error(400, "idempotency_key_required")
        found = [entry for entry in self.received if entry["id"] == claim_id]
        if not found:
            return error(404, "not_found")
        if found[0]["status"] != "pending":
            return error(409, "invalid_state")
        found[0]["status"] = json.loads(request.content)["decision"]
        return httpx.Response(200, json=found[0])

    def _filtered(self, params: httpx.QueryParams) -> list[dict[str, Any]]:
        status = params.get("status", "active")
        kind = params.get("type", "all")
        category = params.get("category", "all")
        text = params.get("queryText", "").lower()
        return [
            entry
            for entry in self.items
            if status in {"all", entry["status"]}
            and kind in {"all", entry["type"]}
            and category in {"all", entry["category"]}
            and text in (entry["title"] + " " + entry["description"]).lower()
        ]

    def client(self, token: str | None = None) -> FindBackApi:
        return FindBackApi(API, token, transport=httpx.MockTransport(self.handle))

    def factory(self, _config: FrontendConfig, token: str | None) -> FindBackApi:
        return self.client(token)

    def last(self, method: str, path: str) -> httpx.Request:
        return [r for r in self.requests if r.method == method and r.url.path == PREFIX + path][-1]


def public(entry: dict[str, Any]) -> ItemPublic:
    return ItemPublic.model_validate(entry)
