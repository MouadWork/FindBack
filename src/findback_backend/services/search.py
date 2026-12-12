"""Search service, browse part (architecture section 7.3 and C4).

The 100 newest items, filtered in Python with the ported ``filterItems``. The
natural-language intent endpoint (consent rule, keyword fallback) is a later phase.
"""

from google.cloud import firestore

from findback_backend.repositories.items import ItemRepository
from findback_backend.search.filters import filter_items
from findback_backend.services.items import item_public
from findback_contracts.items import ItemListResponse
from findback_contracts.search import ItemSearchFilters


class SearchService:
    def __init__(self, client: firestore.Client) -> None:
        self._items = ItemRepository(client)

    def list_items(self, filters: ItemSearchFilters) -> ItemListResponse:
        """``GET /items``: public, so no actor is needed (``allow read: if true``)."""
        found = filter_items(self._items.newest(), filters)
        return ItemListResponse(items=[item_public(item) for item in found])
