"""Typed client for the FindBack API (architecture section 6).

Every call returns a shared contract model or raises ``ApiError``. The client never
decides who may do what: the backend checks every request. The session cookie is
sent as ``Authorization: Bearer`` together with ``X-FindBack-Client: streamlit``.
"""

import json
from collections.abc import Sequence
from types import TracebackType
from typing import Any, Final, Self
from urllib.parse import quote

import httpx

from findback_contracts.account import (
    DELETE_CONFIRMATION,
    AccountDeleteRequest,
    AccountDeleteResponse,
    AccountExport,
)
from findback_contracts.ai import (
    AiFeaturesResponse,
    DescribeFocus,
    DescribePhotoRequest,
    DescribePhotoResponse,
    OwnershipQuestionsRequest,
    OwnershipQuestionsResponse,
    ScamCheckRequest,
    ScamCheckResponse,
)
from findback_contracts.auth import LogoutResponse, MeResponse
from findback_contracts.chats import (
    ChatListResponse,
    ChatView,
    MessageCreateRequest,
    MessageListResponse,
    MessageView,
)
from findback_contracts.claims import (
    ClaimCreateRequest,
    ClaimDecisionRequest,
    ClaimListResponse,
    ClaimView,
    FinderClaimListResponse,
    FinderClaimView,
)
from findback_contracts.common import CreatedResponse, ReadModel
from findback_contracts.enums import ClaimDecision, ClaimRole, ReportTargetType
from findback_contracts.errors import ErrorResponse
from findback_contracts.items import (
    ItemCreateRequest,
    ItemListResponse,
    ItemPublic,
    ItemUpdateRequest,
)
from findback_contracts.matches import MatchRequest, MatchResponse, SimpleMatchResponse
from findback_contracts.notifications import (
    NotificationListResponse,
    NotificationView,
    UnreadCountResponse,
)
from findback_contracts.ops import DiagnosticsResponse
from findback_contracts.photos import PhotoCheckResponse, PhotoRedactResponse, Region
from findback_contracts.reports import ReportCreateRequest
from findback_contracts.search import ItemSearchFilters, SearchIntentRequest, SearchIntentResponse
from findback_contracts.secrets import ItemSecretUpdateRequest, ItemSecretView
from findback_frontend.config import API_PREFIX

CLIENT_HEADERS: Final = {"X-FindBack-Client": "streamlit"}
IDEMPOTENCY_HEADER: Final = "Idempotency-Key"
TIMEOUT_SECONDS: Final = 30.0  # above the backend's 25 s AI limit
# Object detection on a small free host takes many seconds (docs/deployment.md).
PHOTO_TIMEOUT_SECONDS: Final = 75.0
_BOX: Final = {"x", "y", "width", "height"}  # what a suggestion may show is not sent back
MAX_TOKEN_LENGTH: Final = 4096
UNREACHABLE: Final = "backend_unreachable"
BAD_RESPONSE: Final = "bad_response"


class ApiError(Exception):
    """A refused or failed call. ``code`` is the backend's error code or a local one."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code
        self.message = message


def usable_token(token: str | None) -> str | None:
    """A token that can go in a header, or None (never sent if it could break the header)."""
    if not token or len(token) > MAX_TOKEN_LENGTH or not token.isascii():
        return None
    if not all(33 <= ord(char) <= 126 for char in token):
        return None
    return token


def _error_of(response: httpx.Response) -> ApiError:
    try:
        body = ErrorResponse.model_validate(response.json())
    except ValueError:
        return ApiError(response.status_code, f"http_{response.status_code}", "")
    return ApiError(response.status_code, body.code, body.message)


def _item(item_id: str) -> str:
    return f"/items/{quote(item_id, safe='')}"


def _chat(chat_id: str) -> str:
    return f"/chats/{quote(chat_id, safe='')}"


class FindBackApi:
    def __init__(
        self,
        api_url: str,
        token: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = dict(CLIENT_HEADERS)
        self._token = usable_token(token)
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token}"
        self._http = httpx.Client(
            base_url=api_url + API_PREFIX,
            headers=headers,
            timeout=TIMEOUT_SECONDS,
            transport=transport,
            trust_env=False,  # never through a proxy from the environment
            follow_redirects=False,
        )

    @property
    def signed_in(self) -> bool:
        return self._token is not None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._http.close()

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise ApiError(0, UNREACHABLE, "") from None
        if response.is_success:
            return response
        raise _error_of(response)

    def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._send(method, path, **kwargs)
        try:
            return response.json()
        except ValueError:
            raise ApiError(response.status_code, BAD_RESPONSE, "") from None

    def _model[M: ReadModel](self, model: type[M], method: str, path: str, **kwargs: Any) -> M:
        try:
            return model.model_validate(self._json(method, path, **kwargs))
        except ValueError:
            raise ApiError(200, BAD_RESPONSE, "") from None

    # --- public reads -------------------------------------------------------------

    def healthy(self) -> bool:
        try:
            self._send("GET", "/health")
        except ApiError:
            return False
        return True

    def list_items(self, filters: ItemSearchFilters) -> list[ItemPublic]:
        params = filters.model_dump(mode="json", exclude_defaults=True)
        return self._model(ItemListResponse, "GET", "/items", params=params).items

    def get_item(self, item_id: str) -> ItemPublic:
        return self._model(ItemPublic, "GET", f"/items/{quote(item_id, safe='')}")

    def rank_matches(self, item_id: str, *, cloud_consent: bool = False) -> MatchResponse:
        """AI matching. Without ``cloud_consent`` only the server's own AI is asked; only
        an explicit tick by the user sets it, for one comparison."""
        body = MatchRequest(cloud_consent=cloud_consent).model_dump(mode="json")
        path = f"/items/{quote(item_id, safe='')}/matches"
        return self._model(MatchResponse, "POST", path, json=body)

    def simple_matches(self, item_id: str) -> SimpleMatchResponse:
        path = f"/items/{quote(item_id, safe='')}/matches/simple"
        return self._model(SimpleMatchResponse, "GET", path)

    def search_intent(self, query: str, *, cloud_consent: bool = False) -> SearchIntentResponse:
        """Filters read from a search text (smart search).

        Without ``cloud_consent`` the text never leaves the FindBack server. Only an
        explicit tick by the user sets it, for one search. Arabic script without it is
        refused with ``consent_required``.
        """
        body = SearchIntentRequest(query=query, cloud_consent=cloud_consent).model_dump(mode="json")
        return self._model(SearchIntentResponse, "POST", "/search/intent", json=body)

    # --- signed in ----------------------------------------------------------------

    def me(self) -> MeResponse:
        return self._model(MeResponse, "GET", "/me")

    def my_items(self) -> list[ItemPublic]:
        return self._model(ItemListResponse, "GET", "/me/items").items

    def export_account(self) -> AccountExport:
        """Everything the server stores about the signed-in user (``GET /me/export``)."""
        return self._model(AccountExport, "GET", "/me/export")

    def delete_account(self) -> AccountDeleteResponse:
        """Delete the signed-in user's account; the answer's ticket ends the session.

        Only call this after the user typed the confirmation word: the server checks it
        again, and the deletion cannot be undone.
        """
        body = AccountDeleteRequest(confirmation=DELETE_CONFIRMATION).model_dump(mode="json")
        return self._model(AccountDeleteResponse, "POST", "/me/delete", json=body)

    def ai_features(self) -> AiFeaturesResponse:
        """Which AI features work on this server now (public)."""
        return self._model(AiFeaturesResponse, "GET", "/ai/features")

    def ownership_questions(
        self, title: str, description: str, *, cloud_consent: bool = False
    ) -> OwnershipQuestionsResponse:
        """Suggested ownership questions for a post, from its public title and description.

        The server's own AI, or the cloud AI with ``cloud_consent``; with neither it answers
        with static templates (``source`` is then None). The item's private details are
        never sent.
        """
        body = OwnershipQuestionsRequest(
            title=title, description=description, cloud_consent=cloud_consent
        ).model_dump(mode="json", exclude=None if cloud_consent else {"cloud_consent"})
        return self._model(OwnershipQuestionsResponse, "POST", "/ai/ownership-questions", json=body)

    def create_item(self, request: ItemCreateRequest, idempotency_key: str) -> str:
        created = self._model(
            CreatedResponse,
            "POST",
            "/items",
            json=request.model_dump(mode="json", exclude_none=True),
            headers={IDEMPOTENCY_HEADER: idempotency_key},
            timeout=PHOTO_TIMEOUT_SECONDS,
        )
        return created.id

    def check_photo(self, photo: bytes, filename: str, content_type: str) -> PhotoCheckResponse:
        return self._model(
            PhotoCheckResponse,
            "POST",
            "/photos/check",
            files={"photo": (filename, photo, content_type)},
            timeout=PHOTO_TIMEOUT_SECONDS,
        )

    def redact_photo(
        self,
        photo: bytes,
        filename: str,
        content_type: str,
        check_token: str,
        regions: Sequence[Region],
    ) -> PhotoRedactResponse:
        fields = {
            "checkToken": check_token,
            "regions": json.dumps(
                [region.model_dump(mode="json", include=_BOX) for region in regions]
            ),
            "reviewed": "true",
        }
        return self._model(
            PhotoRedactResponse,
            "POST",
            "/photos/redact",
            data=fields,
            files={"photo": (filename, photo, content_type)},
            timeout=PHOTO_TIMEOUT_SECONDS,
        )

    def describe_photo(
        self,
        thumbnail_data_url: str,
        approval_token: str,
        *,
        cloud_consent: bool = False,
        focus: DescribeFocus | None = None,
    ) -> DescribePhotoResponse:
        """Suggested details for a thumbnail approved by ``/photos/redact``.

        Only that blurred thumbnail and its approval token are sent, never the original
        photo. Without an AI provider the server answers ``temporarily_unavailable``.
        Without ``cloud_consent`` (an explicit tick, for one request) only the server's
        own AI may read it.
        """
        body = DescribePhotoRequest(
            thumbnail_data_url=thumbnail_data_url,
            approval_token=approval_token,
            cloud_consent=cloud_consent,
            focus=focus,
        ).model_dump(mode="json", exclude_none=True)
        return self._model(DescribePhotoResponse, "POST", "/photos/describe", json=body)

    def update_item(self, item_id: str, request: ItemUpdateRequest) -> ItemPublic:
        """Full replace (``PUT``). Without a new thumbnail the stored one is kept."""
        body = request.model_dump(mode="json", exclude_none=True)
        return self._model(ItemPublic, "PUT", _item(item_id), json=body)

    def delete_item(self, item_id: str) -> None:
        self._send("DELETE", _item(item_id))

    def item_secret(self, item_id: str) -> ItemSecretView:
        """The owner's private proof notes. Never shown to anyone else."""
        return self._model(ItemSecretView, "GET", _item(item_id) + "/secret")

    def update_item_secret(self, item_id: str, expected_details: str) -> ItemSecretView:
        body = ItemSecretUpdateRequest(expected_details=expected_details).model_dump(mode="json")
        return self._model(ItemSecretView, "PUT", _item(item_id) + "/secret", json=body)

    # --- claims -------------------------------------------------------------------

    def submit_claim(self, item_id: str, answers: Sequence[str], idempotency_key: str) -> str:
        body = ClaimCreateRequest(answers=list(answers)).model_dump(mode="json")
        created = self._model(
            CreatedResponse,
            "POST",
            _item(item_id) + "/claims",
            json=body,
            headers={IDEMPOTENCY_HEADER: idempotency_key},
        )
        return created.id

    def my_claims(self) -> list[ClaimView]:
        params = {"role": ClaimRole.CLAIMANT.value}
        return self._model(ClaimListResponse, "GET", "/claims", params=params).claims

    def claims_received(self) -> list[FinderClaimView]:
        """Claims on my items, with my own proof notes for comparison."""
        params = {"role": ClaimRole.FINDER.value}
        return self._model(FinderClaimListResponse, "GET", "/claims", params=params).claims

    def decide_claim(
        self, claim_id: str, decision: ClaimDecision, idempotency_key: str
    ) -> ClaimView:
        body = ClaimDecisionRequest(decision=decision).model_dump(mode="json")
        return self._model(
            ClaimView,
            "POST",
            f"/claims/{quote(claim_id, safe='')}/decision",
            json=body,
            headers={IDEMPOTENCY_HEADER: idempotency_key},
        )

    # --- chats --------------------------------------------------------------------

    def list_chats(self) -> list[ChatView]:
        return self._model(ChatListResponse, "GET", "/chats").chats

    def get_chat(self, chat_id: str) -> ChatView:
        return self._model(ChatView, "GET", _chat(chat_id))

    def chat_messages(self, chat_id: str, after: str | None = None) -> MessageListResponse:
        """Oldest first. ``after`` is the previous page's ``next_cursor``."""
        params = {} if after is None else {"after": after}
        return self._model(MessageListResponse, "GET", _chat(chat_id) + "/messages", params=params)

    def send_message(self, chat_id: str, text: str, idempotency_key: str) -> MessageView:
        body = MessageCreateRequest(text=text).model_dump(mode="json")
        return self._model(
            MessageView,
            "POST",
            _chat(chat_id) + "/messages",
            json=body,
            headers={IDEMPOTENCY_HEADER: idempotency_key},
        )

    def block_chat(self, chat_id: str, idempotency_key: str) -> ChatView:
        return self._model(
            ChatView,
            "POST",
            _chat(chat_id) + "/block",
            headers={IDEMPOTENCY_HEADER: idempotency_key},
        )

    def return_through_chat(self, chat_id: str, idempotency_key: str) -> ChatView:
        """Finder only: closes the chat and marks the item returned."""
        return self._model(
            ChatView,
            "POST",
            _chat(chat_id) + "/return",
            headers={IDEMPOTENCY_HEADER: idempotency_key},
        )

    def scam_check(self, chat_id: str, *, cloud_consent: bool = False) -> ScamCheckResponse:
        """The server reads the messages itself; only a consent is ever sent from here."""
        path = _chat(chat_id) + "/scam-check"
        if not cloud_consent:
            return self._model(ScamCheckResponse, "POST", path)
        body = ScamCheckRequest(cloud_consent=True).model_dump(mode="json")
        return self._model(ScamCheckResponse, "POST", path, json=body)

    def report(
        self, target_type: ReportTargetType, target_id: str, reason: str, idempotency_key: str
    ) -> str:
        body = ReportCreateRequest(
            target_type=target_type, target_id=target_id, reason=reason
        ).model_dump(mode="json")
        created = self._model(
            CreatedResponse,
            "POST",
            "/reports",
            json=body,
            headers={IDEMPOTENCY_HEADER: idempotency_key},
        )
        return created.id

    # --- notifications ------------------------------------------------------------

    def notifications(self) -> list[NotificationView]:
        return self._model(NotificationListResponse, "GET", "/notifications").notifications

    def unread_count(self) -> int:
        return self._model(UnreadCountResponse, "GET", "/notifications/unread-count").count

    def mark_notification_read(self, notification_id: str) -> NotificationView:
        path = f"/notifications/{quote(notification_id, safe='')}/read"
        return self._model(NotificationView, "POST", path)

    def mark_all_notifications_read(self) -> int:
        """Returns the unread count afterwards."""
        return self._model(UnreadCountResponse, "POST", "/notifications/read-all").count

    # --- development diagnostics ---------------------------------------------------

    def diagnostics(self) -> DiagnosticsResponse | None:
        """Status labels from ``GET /diagnostics``; None where the route does not exist.

        The backend mounts it in development and test only (decision D9), so a 404 means
        "not available on this server", never an error to show.
        """
        try:
            return self._model(DiagnosticsResponse, "GET", "/diagnostics")
        except ApiError as error:
            if error.status == 404:
                return None
            raise

    def logout(self) -> str:
        """Revoke the session; returns the single-use ticket for ``logout/complete``."""
        return self._model(LogoutResponse, "POST", "/auth/logout").ticket
