"""Search service (architecture sections 7.3, 8.3 and C4).

Browsing: the 100 newest items, filtered in Python with the ported ``filterItems``.

Natural-language search: without the user's consent the query stays on this server, in
any language, and Arabic script is refused with ``409 consent_required`` as in the
original. When no AI gives a usable answer, the local keyword parser does.
"""

from google.cloud import firestore

from findback_backend.ai.providers.base import AIUnavailableError
from findback_backend.ai.router import AIRouters
from findback_backend.ai.tasks.search_intent import extract_search_intent, has_arabic_script
from findback_backend.policies.decision import DenyReason
from findback_backend.repositories.items import ItemRepository
from findback_backend.search.basic_intent import parse_basic_search_intent
from findback_backend.search.filters import filter_items
from findback_backend.services.errors import ServiceError
from findback_backend.services.items import item_public
from findback_contracts.errors import ErrorCode
from findback_contracts.items import ItemListResponse
from findback_contracts.search import ItemSearchFilters, SearchIntentRequest, SearchIntentResponse


class SearchService:
    def __init__(self, client: firestore.Client, ai: AIRouters) -> None:
        self._ai = ai
        self._items = ItemRepository(client)

    def list_items(self, filters: ItemSearchFilters) -> ItemListResponse:
        """``GET /items``: public, so no actor is needed (``allow read: if true``)."""
        found = filter_items(self._items.newest(), filters)
        return ItemListResponse(items=[item_public(item) for item in found])

    def intent(self, request: SearchIntentRequest) -> SearchIntentResponse:
        """``POST /search/intent``. ``source`` is None when the keyword parser answered."""
        if has_arabic_script(request.query) and not request.cloud_consent:
            raise ServiceError(
                DenyReason.INVALID_REQUEST, "search.intent.consent", ErrorCode.CONSENT_REQUIRED
            )
        try:
            return extract_search_intent(
                self._ai, request.query, cloud_consent=request.cloud_consent
            )
        except AIUnavailableError:
            basic = parse_basic_search_intent(request.query)
            return SearchIntentResponse(
                keywords=list(basic.keywords), category=basic.category, color=basic.color
            )
