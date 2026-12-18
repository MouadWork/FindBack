"""Search contracts: browse filters and the natural-language intent endpoint.

``ItemSearchFilters`` mirrors the original ``ItemSearchFilters`` and
``DEFAULT_SEARCH_FILTERS`` (``src/lib/searchFilter.ts``) exactly.
"""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints

from findback_contracts.ai import AIResult
from findback_contracts.common import WriteModel
from findback_contracts.enums import ItemCategory, ItemStatus, ItemType
from findback_contracts.limits import SEARCH_QUERY_MAX


class ItemSearchFilters(WriteModel):
    """Browse filters. Defaults are the original defaults: active items, everything else open."""

    query_text: str = ""
    keywords: list[str] = Field(default_factory=list)
    type: ItemType | Literal["all"] = "all"
    category: ItemCategory | Literal["all"] = "all"
    color: str = ""
    campus_area: str = ""
    date_from: str = ""
    date_to: str = ""
    status: ItemStatus | Literal["all"] = ItemStatus.ACTIVE


class SearchIntentRequest(WriteModel):
    """``POST /search/intent``. An empty query is not searched, as in the original.

    ``cloud_consent``: the user allows this query to be sent to the cloud AI. Without it
    the query never leaves the FindBack server. Only a JSON ``true`` is consent: "yes",
    "1" or 1 are refused, never read as a yes.
    """

    query: Annotated[str, StringConstraints(min_length=1, max_length=SEARCH_QUERY_MAX)]
    cloud_consent: StrictBool = False


class SearchIntentResponse(AIResult):
    """Filters extracted from a query. ``source`` is None for the local keyword parser."""

    keywords: list[str] = Field(default_factory=list)
    type: ItemType | None = None
    category: ItemCategory | None = None
    color: str | None = None
    campus_area: str | None = None
